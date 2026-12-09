import builtins
import json
import logging
import math
import queue
import subprocess
import threading
import time
import uuid

from .compare import matches

logger = logging.getLogger("coderace.sandbox")

IMAGE = "coderace-sandbox"
MAX_TIME_MS = 2000
MAX_MEMORY_MB = 128
CPUS = "0.5"
STARTUP_TIMEOUT_S = 15
OUTPUT_LIMIT_BYTES = 1_000_000

ACCEPTED = "accepted"
WRONG_ANSWER = "wrong_answer"
COMPILE_ERROR = "compile_error"
RUNTIME_ERROR = "runtime_error"
TIME_LIMIT = "time_limit_exceeded"
MEMORY_LIMIT = "memory_limit_exceeded"
OUTPUT_LIMIT = "output_limit_exceeded"
INTERNAL_ERROR = "internal_error"
NOT_RUN = "not_run"

BUILTIN_ERRORS = {name for name, value in vars(builtins).items()
                  if isinstance(value, type) and issubclass(value, BaseException)}


MAX_DEPTH = 100


def _safe_text(value, limit: int) -> str:
    return str(value)[:limit].encode("utf-8", "replace").decode("utf-8")


def _is_safe_json(value) -> bool:
    stack = [(value, 0)]
    while stack:
        item, depth = stack.pop()
        if depth > MAX_DEPTH:
            return False
        if isinstance(item, float) and not math.isfinite(item):
            return False
        if isinstance(item, str):
            try:
                item.encode("utf-8")
            except UnicodeEncodeError:
                return False
        elif isinstance(item, list):
            stack.extend((child, depth + 1) for child in item)
        elif isinstance(item, dict):
            stack.extend((child, depth + 1) for pair in item.items() for child in pair)
    return True


class _Stop(Exception):
    def __init__(self, verdict: str):
        super().__init__(verdict)
        self.verdict = verdict


def docker_command(name: str, memory_mb: int) -> list[str]:
    return [
        "docker", "run", "--interactive", "--name", name,
        "--label", "coderace-sandbox",
        "--pull", "never",
        "--network", "none",
        "--memory", f"{memory_mb}m",
        "--memory-swap", f"{memory_mb}m",
        "--cpus", CPUS,
        "--pids-limit", "64",
        "--read-only",
        "--ipc", "none",
        "--user", "65534:65534",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--ulimit", "nofile=64:64",
        "--ulimit", "fsize=0:0",
        "--ulimit", "core=0:0",
        "--log-driver", "none",
        IMAGE,
    ]


class _Container:
    def __init__(self, memory_mb: int):
        self.name = f"coderace-{uuid.uuid4().hex}"
        self.process = subprocess.Popen(
            docker_command(self.name, memory_mb),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        self.lines: queue.Queue = queue.Queue()
        self.docker_errors = b""
        self._readers = [threading.Thread(target=self._read_stdout, daemon=True),
                         threading.Thread(target=self._read_stderr, daemon=True)]
        for reader in self._readers:
            reader.start()

    def _read_stdout(self):
        buffer, total = b"", 0
        while chunk := self.process.stdout.read1(65536):
            total += len(chunk)
            if total > OUTPUT_LIMIT_BYTES:
                self.lines.put(OUTPUT_LIMIT)
                return
            buffer += chunk
            *complete, buffer = buffer.split(b"\n")
            for line in complete:
                self.lines.put(line)
        self.lines.put(None)

    def _read_stderr(self):
        while chunk := self.process.stderr.read1(4096):
            self.docker_errors = (self.docker_errors + chunk)[-4000:]

    def send(self, message: dict, deadline: float):
        data = (json.dumps(message) + "\n").encode()

        def write():
            try:
                self.process.stdin.write(data)
                self.process.stdin.flush()
            except (OSError, ValueError):
                pass

        writer = threading.Thread(target=write, daemon=True)
        writer.start()
        writer.join(max(0.0, deadline - time.monotonic()))
        if writer.is_alive():
            raise _Stop(TIME_LIMIT)

    def receive(self, deadline: float) -> dict | None:
        try:
            line = self.lines.get(timeout=max(0.0, deadline - time.monotonic()))
        except queue.Empty:
            raise _Stop(TIME_LIMIT) from None
        if line is None:
            return None
        if line == OUTPUT_LIMIT:
            raise _Stop(OUTPUT_LIMIT)
        try:
            message = json.loads(line)
        except (ValueError, RecursionError):
            raise _Stop(RUNTIME_ERROR) from None
        if not isinstance(message, dict):
            raise _Stop(RUNTIME_ERROR)
        return message

    def out_of_memory(self) -> bool:
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            return False
        state = subprocess.run(
            ["docker", "inspect", "--format", "{{.State.OOMKilled}}", self.name],
            capture_output=True, text=True, timeout=10,
        )
        return state.stdout.strip() == "true" or self.process.returncode == 137

    def remove(self):
        try:
            subprocess.run(["docker", "rm", "--force", self.name],
                           capture_output=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            logger.error("Could not remove container %s", self.name)
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()
        for reader in self._readers:
            reader.join(timeout=2)
        for pipe in (self.process.stdin, self.process.stdout, self.process.stderr):
            try:
                pipe.close()
            except OSError:
                pass


def _clean_error(raw, hidden: bool) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    name = _safe_text(raw.get("type", "Error"), 60)
    line = raw.get("line") if type(raw.get("line")) is int else None
    if hidden:
        return {"type": name if name in BUILTIN_ERRORS else "Error",
                "message": None, "line": None}
    return {"type": name, "message": _safe_text(raw.get("message", ""), 500), "line": line}


def _judge(reply: dict, test: dict, report: dict):
    hidden = report["hidden"]
    if type(reply.get("memory_kb")) is int:
        report["memory_kb"] = reply["memory_kb"]
    if not hidden:
        report["input"] = test["input"]
        report["expected"] = test["expected"]
        report["stdout"] = _safe_text(reply.get("stdout", ""), 4000)

    if reply.get("memory_error"):
        report["status"] = MEMORY_LIMIT
    elif "error" in reply:
        report["status"] = RUNTIME_ERROR
        report["error"] = _clean_error(reply["error"], hidden)
    elif "output" not in reply or not _is_safe_json(reply["output"]):
        report["status"] = RUNTIME_ERROR
    else:
        correct = matches(reply["output"], test["expected"])
        report["status"] = ACCEPTED if correct else WRONG_ANSWER
        if not hidden:
            report["output"] = reply["output"]


def execute(code: str, function_name: str, tests: list[dict], *, scope: str = "all",
            time_limit_ms: int = MAX_TIME_MS, memory_limit_mb: int = MAX_MEMORY_MB) -> dict:
    if scope not in ("visible", "all"):
        raise ValueError("scope must be 'visible' or 'all'")
    if scope == "visible":
        tests = [t for t in tests if not t["hidden"]]
    order = sorted(range(len(tests)), key=lambda i: bool(tests[i]["hidden"]))
    if not order:
        raise ValueError("there are no tests to run")
    time_limit_ms = min(time_limit_ms, MAX_TIME_MS)
    memory_limit_mb = min(memory_limit_mb, MAX_MEMORY_MB)

    reports = [{"index": i, "hidden": bool(t["hidden"]), "status": NOT_RUN,
                "runtime_ms": None} for i, t in enumerate(tests)]
    failure = None
    load_error = None
    current = None
    started = finished = None
    container = None
    try:
        container = _Container(memory_limit_mb)
        startup_deadline = time.monotonic() + STARTUP_TIMEOUT_S
        try:
            container.send({"code": code, "function_name": function_name}, startup_deadline)
            first = container.receive(startup_deadline)
        except _Stop:
            first = None
        if not first or first.get("type") != "ready":
            logger.error("Sandbox did not start: %s",
                         container.docker_errors.decode(errors="replace"))
            raise _Stop(INTERNAL_ERROR)

        started = time.monotonic()
        deadline = started + time_limit_ms / 1000

        def expect() -> dict:
            message = container.receive(deadline)
            if message is None:
                raise _Stop(MEMORY_LIMIT if container.out_of_memory() else RUNTIME_ERROR)
            return message

        loaded = expect()
        if loaded.get("type") == "load_error":
            kind = loaded.get("kind")
            if kind not in (COMPILE_ERROR, RUNTIME_ERROR, MEMORY_LIMIT):
                kind = RUNTIME_ERROR
            if "error" in loaded:
                load_error = _clean_error(loaded["error"], hidden=False)
            raise _Stop(kind)
        if loaded.get("type") != "loaded":
            raise _Stop(RUNTIME_ERROR)

        for current in order:
            sent = time.monotonic()
            container.send({"input": tests[current]["input"]}, deadline)
            reply = expect()
            if reply.get("type") != "result":
                raise _Stop(RUNTIME_ERROR)
            reports[current]["runtime_ms"] = round((time.monotonic() - sent) * 1000, 2)
            _judge(reply, tests[current], reports[current])
            if reports[current]["status"] == MEMORY_LIMIT:
                raise _Stop(MEMORY_LIMIT)
        current = None
    except _Stop as stop:
        failure = stop.verdict
        if current is not None:
            reports[current]["status"] = failure
    except (OSError, subprocess.SubprocessError):
        logger.exception("Could not use Docker")
        failure = INTERNAL_ERROR
    finally:
        finished = time.monotonic()
        if container is not None:
            container.remove()

    passed = sum(r["status"] == ACCEPTED for r in reports)
    if failure:
        verdict = failure
    else:
        verdict = next((reports[i]["status"] for i in order
                        if reports[i]["status"] != ACCEPTED), ACCEPTED)
    total = len(reports)
    return {
        "verdict": verdict,
        "passed": passed,
        "total": total,
        "scope": scope,
        "message": _message(verdict, passed, total, time_limit_ms, memory_limit_mb),
        "runtime_ms": round((finished - started) * 1000, 2) if started else None,
        "memory_kb": max((r.get("memory_kb", 0) for r in reports), default=0) or None,
        "error": load_error,
        "tests": reports,
    }


def _message(verdict: str, passed: int, total: int, time_ms: int, memory_mb: int) -> str:
    texts = {
        ACCEPTED: "All tests passed",
        WRONG_ANSWER: "Wrong answer",
        COMPILE_ERROR: "Syntax error",
        RUNTIME_ERROR: "Runtime error",
        TIME_LIMIT: f"Time Limit Exceeded ({time_ms / 1000:g} s)",
        MEMORY_LIMIT: f"Memory Limit Exceeded ({memory_mb} MB)",
        OUTPUT_LIMIT: "Output Limit Exceeded",
        INTERNAL_ERROR: "The judge could not run your code, please try again",
    }
    return f"{texts[verdict]} - {passed}/{total} tests passed"
