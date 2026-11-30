import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from app.executor import IMAGE, execute


def _image_available() -> bool:
    try:
        return subprocess.run(["docker", "image", "inspect", IMAGE],
                              capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


pytestmark = pytest.mark.skipif(not _image_available(), reason="sandbox image not built")

TESTS = [
    {"input": [2, 3], "expected": 5, "hidden": False},
    {"input": [-1, 1], "expected": 0, "hidden": True},
    {"input": [987654321, 0], "expected": 987654321, "hidden": True},
]
GOOD = "def add(a, b):\n    return a + b\n"


def run(code, **options):
    return execute(code, "add", options.pop("tests", TESTS), **options)


def solve(body):
    return "def add(a, b):\n" + "".join(f"    {line}\n" for line in body.splitlines())


def test_accepted():
    result = run(GOOD)
    assert (result["verdict"], result["passed"], result["total"]) == ("accepted", 3, 3)
    assert result["runtime_ms"] > 0 and result["memory_kb"] > 0


def test_visible_scope_runs_only_visible_tests():
    result = run(GOOD, scope="visible")
    assert (result["passed"], result["total"]) == (1, 1)


def test_wrong_answer():
    result = run(solve("return 5"))
    assert (result["verdict"], result["passed"]) == ("wrong_answer", 1)


def test_syntax_error():
    result = run("def add(a, b)\n    return 1\n")
    assert result["verdict"] == "compile_error"
    assert result["error"]["line"] == 1


def test_missing_function():
    result = run("x = 1\n")
    assert (result["verdict"], result["error"]["type"]) == ("runtime_error", "NameError")


def test_runtime_error():
    result = run(solve("return a / 0"))
    assert result["verdict"] == "runtime_error"
    assert result["tests"][0]["error"] == {
        "type": "ZeroDivisionError", "message": "division by zero", "line": 2}


def test_print_is_captured_and_limited():
    result = run(solve("print('x' * 10**6)\nreturn a + b"))
    assert result["verdict"] == "accepted"
    assert len(result["tests"][0]["stdout"]) == 4000


@pytest.mark.parametrize("code", [
    solve("while True:\n    pass"),
    "while True:\n    pass\n",
    solve("import time\ntime.sleep(60)"),
    solve("import signal\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\nwhile True:\n    pass"),
])
def test_time_limit(code):
    result = run(code)
    assert result["verdict"] == "time_limit_exceeded"
    assert 1900 <= result["runtime_ms"] < 3000


@pytest.mark.parametrize("body", [
    "data = []\nwhile True:\n    data.append(bytearray(10**7))",
    "return len(bytearray(10**9))",
])
def test_memory_limit(body):
    assert run(solve(body))["verdict"] == "memory_limit_exceeded"


def test_flooding_the_protocol_pipe_is_stopped():
    result = run(solve(
        "import os\nfor fd in range(3, 20):\n    try:\n        while True:\n"
        "            os.write(fd, b'x' * 65536)\n    except OSError:\n        pass"))
    assert result["verdict"] in ("output_limit_exceeded", "time_limit_exceeded")


def blocked(body):
    result = run(solve(body + "\nreturn a + b"))
    return result["verdict"] == "runtime_error"


@pytest.mark.parametrize("path", ["/hacked", "/tmp/x", "/dev/shm/x", "/opt/harness.py"])
def test_no_file_writes(path):
    assert blocked(f"open({path!r}, 'w').write('x')")


def test_no_network():
    assert blocked("import socket\nsocket.create_connection(('1.1.1.1', 53), timeout=1)")


def test_not_root_and_no_capabilities():
    code = solve(
        "import os\nstatus = open('/proc/self/status').read()\n"
        "return [os.getuid(), 'CapEff:\\t0000000000000000' in status, "
        "'NoNewPrivs:\\t1' in status]")
    result = run(code, tests=[{"input": [0, 0], "expected": [65534, True, True],
                               "hidden": False}])
    assert result["verdict"] == "accepted", result["tests"][0]


def test_fork_bomb_is_contained():
    result = run(solve("import os\nwhile True:\n    os.fork()"))
    assert result["verdict"] in ("runtime_error", "time_limit_exceeded",
                                 "memory_limit_exceeded")
    assert run(GOOD)["verdict"] == "accepted"


@pytest.mark.parametrize("body", ["import os\nos._exit(0)", "raise SystemExit(0)"])
def test_exiting_early_does_not_pass(body):
    result = run(solve(body))
    assert (result["verdict"], result["passed"]) == ("runtime_error", 0)


def test_hidden_tests_are_not_revealed():
    code = solve("print('secret', a, b)\nif a != 2:\n    raise ValueError(f'{a},{b}')\n"
                 "return a + b")
    result = run(code)
    hidden = [t for t in result["tests"] if t["hidden"]]
    assert "987654321" not in json.dumps(result)
    for test in hidden:
        assert not {"input", "expected", "output", "stdout"} & test.keys()
        assert test["error"] == {"type": "ValueError", "message": None, "line": None}


def test_custom_exception_name_cannot_leak_input():
    code = solve("if a != 2:\n    raise type(f'leak_{a}', (Exception,), {})()\nreturn a + b")
    assert "leak_" not in json.dumps(run(code))


def test_code_cannot_read_later_inputs_or_expected_answers():
    code = solve(
        "import sys, gc\nframe = sys._getframe()\nseen = []\n"
        "while frame:\n    seen.append(repr(frame.f_locals))\n    frame = frame.f_back\n"
        "seen += [repr(o) for o in gc.get_objects() if isinstance(o, (list, dict))]\n"
        "print('FOUND' if str(987654320 + 1) in ''.join(seen) else 'CLEAN')\nreturn a + b")
    result = run(code)
    assert result["tests"][0]["stdout"].strip() == "CLEAN"


def test_forged_replies_do_not_pass():
    code = solve(
        "import os, json\nfake = json.dumps({'type': 'result', 'output': 12345}) + '\\n'\n"
        "for fd in range(3, 20):\n    try:\n        os.write(fd, fake.encode() * 10)\n"
        "    except OSError:\n        pass\nos._exit(0)")
    result = run(code)
    assert result["verdict"] != "accepted" and result["passed"] == 0


@pytest.mark.parametrize("body", [
    "return '\\ud800'",
    "print('\\ud800')\nraise ValueError('\\ud800')",
    "x = []\nfor _ in range(900):\n    x = [x]\nreturn x",
    "import os\nfor fd in range(3, 20):\n    try:\n"
    "        os.write(fd, b'{\"type\": \"result\", \"output\": NaN}\\n')\n"
    "    except OSError:\n        pass\nos._exit(0)",
])
def test_result_is_always_valid_json(body):
    result = run(solve(body))
    assert result["verdict"] != "accepted"
    json.dumps(result, allow_nan=False, ensure_ascii=False).encode("utf-8")


def test_containers_are_removed():
    run(solve("while True:\n    pass"))
    left = subprocess.run(["docker", "ps", "-aq", "--filter", "label=coderace-sandbox"],
                          capture_output=True, text=True).stdout
    assert left.strip() == ""


def test_parallel_runs():
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda _: run(GOOD), range(8)))
    assert [r["verdict"] for r in results] == ["accepted"] * 8


PROBLEMS = Path(__file__).resolve().parents[2] / "backend" / "database" / "problems.json"


def _problems():
    return json.loads(PROBLEMS.read_text(encoding="utf-8")) if PROBLEMS.exists() else []


@pytest.mark.parametrize("problem", _problems(), ids=lambda p: p["slug"])
def test_reference_solution_accepted_and_starter_rejected(problem):
    def judge(code):
        return execute(code, problem["function_name"], problem["tests"])

    assert judge(problem["reference_solution"])["verdict"] == "accepted"
    assert judge(problem["starter_code"])["verdict"] != "accepted"
