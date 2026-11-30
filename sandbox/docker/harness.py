import io
import json
import os
import resource
import sys
import traceback

STDOUT_LIMIT = 4000
MESSAGE_LIMIT = 500
RESULT_LIMIT = 200_000


class CappedOutput(io.TextIOBase):
    def __init__(self):
        self.parts, self.size = [], 0

    def writable(self):
        return True

    def write(self, text):
        room = STDOUT_LIMIT - self.size
        if room > 0:
            self.parts.append(str(text[:room]))
            self.size += len(self.parts[-1])
        return len(text)

    def value(self):
        return "".join(self.parts)


def describe(error):
    line = None
    if isinstance(error, SyntaxError) and error.filename == "solution.py":
        line = error.lineno
    else:
        for frame in traceback.extract_tb(error.__traceback__):
            if frame.filename == "solution.py":
                line = frame.lineno
    try:
        message = str(error.msg if isinstance(error, SyntaxError) else error)
    except BaseException:
        message = "<no message>"
    return {"type": type(error).__name__, "message": message[:MESSAGE_LIMIT], "line": line}


def main():
    commands = os.fdopen(os.dup(0), "r", encoding="utf-8")
    replies = os.fdopen(os.dup(1), "w", encoding="utf-8")
    devnull = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        os.dup2(devnull, fd)
    sys.stdin = io.StringIO()

    def send(message):
        replies.write(json.dumps(message) + "\n")
        replies.flush()

    def peak_memory_kb():
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss

    job = json.loads(commands.readline())
    send({"type": "ready"})

    sys.stdout = sys.stderr = CappedOutput()
    namespace = {"__name__": "solution"}
    try:
        exec(compile(job["code"], "solution.py", "exec"), namespace)
        function = namespace.get(job["function_name"])
        if not callable(function):
            raise NameError(f"function '{job['function_name']}' is not defined")
    except SyntaxError as error:
        send({"type": "load_error", "kind": "compile_error", "error": describe(error)})
        return
    except MemoryError:
        send({"type": "load_error", "kind": "memory_limit_exceeded"})
        return
    except BaseException as error:
        send({"type": "load_error", "kind": "runtime_error", "error": describe(error)})
        return
    send({"type": "loaded"})

    for line in commands:
        args = json.loads(line)["input"]
        output = sys.stdout = sys.stderr = CappedOutput()
        reply = {"type": "result"}
        try:
            value = function(*args)
            text = json.dumps(value, allow_nan=False)
            if len(text) > RESULT_LIMIT:
                raise ValueError("return value is too large")
            reply["output"] = json.loads(text)
        except MemoryError:
            reply["memory_error"] = True
        except BaseException as error:
            reply["error"] = describe(error)
        reply["stdout"] = output.value()
        reply["memory_kb"] = peak_memory_kb()
        send(reply)


if __name__ == "__main__":
    main()
    os._exit(0)
