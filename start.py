"""Starts the whole CodeRace project on this computer.

start.bat         -> play on this computer
start-online.bat  -> also open the site to the internet with a temporary link (--online)
"""
import ctypes
import os
import re
import secrets
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

REPO = Path(__file__).resolve().parent
VENV = REPO / ".venv"
PY = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
LOGS = REPO / "logs"
DB_ENV = REPO / "db.env"
DB_PORT = 3307  # not 3306, so it does not conflict with an installed MySQL
DB_CONTAINER = "coderace-mysql"

SERVICES = [  # name, folder, command, port, health address
    ("api", "backend", ["-m", "uvicorn", "app.main:app", "--port", "8000"], 8000, "/api/health"),
    ("sandbox", "sandbox", ["-m", "uvicorn", "app.main:app", "--port", "8001"], 8001, "/api/health"),
    ("realtime", "realtime", ["-m", "uvicorn", "main:app", "--port", "8002"], 8002, "/health"),
    ("site", "frontend", ["-m", "http.server", "5500", "--bind", "127.0.0.1"], 5500, "/index.html"),
]


ONLINE = "--online" in sys.argv
GATEWAY_PORT = 8090
TUNNEL = "coderace-tunnel"
if ONLINE:
    SERVICES.append(("gateway", "online", [
        "-m", "uvicorn", "gateway:app", "--port", str(GATEWAY_PORT),
        "--no-access-log", "--log-level", "warning", "--ws-max-size", "400000"], GATEWAY_PORT, "/health"))


def stop(text):
    raise SystemExit(f"\nERROR: {text}")


def docker(*args):
    return subprocess.run(["docker", *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def busy(port):
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


def read_env(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))


def check_computer():
    try:
        ready = docker("info").returncode == 0
    except FileNotFoundError:
        stop("Docker was not found. Install Docker Desktop.")
    if not ready:
        stop("Docker is not running. Open Docker Desktop, wait until it is ready and run start.bat again.")
    taken = [str(s[3]) for s in SERVICES if busy(s[3])]
    if taken:
        stop(f"port already in use: {', '.join(taken)}. Close the old server windows and run start.bat again.")


def install_packages():
    done = VENV / "installed.txt"
    files = [REPO / name / "requirements.txt" for name in ("backend", "sandbox", "realtime")]
    wanted = "\n".join(f.read_text(encoding="utf-8") for f in files)
    if done.exists() and done.read_text(encoding="utf-8") == wanted:
        return
    print("   the first time takes a few minutes")
    if not PY.exists():
        subprocess.run([sys.executable, "-m", "venv", str(VENV)], check=True)
    command = [str(PY), "-m", "pip", "install", "-q", "--disable-pip-version-check"]
    for file in files:
        command += ["-r", str(file)]
    if subprocess.run(command).returncode != 0:
        stop("could not install the Python packages. Check the internet connection.")
    done.write_text(wanted, encoding="utf-8")


def write_settings():
    """Create the .env files with random passwords. Existing files are not changed."""
    backend = REPO / "backend/.env"
    if not backend.exists():
        backend.write_text(
            f"DB_HOST=127.0.0.1\nDB_PORT={DB_PORT}\nDB_USER=coderace_app\n"
            f"DB_PASSWORD={secrets.token_hex(24)}\nDB_NAME=coderace\n"
            f"JWT_SECRET_KEY={secrets.token_urlsafe(48)}\n"
            f"INTERNAL_API_KEY={secrets.token_urlsafe(48)}\n", encoding="utf-8")
    values = read_env(backend)
    key = f"INTERNAL_API_KEY={values['INTERNAL_API_KEY']}\n"
    for name, extra in (("sandbox", ""), ("realtime", "MATCH_DURATION_SECONDS=300\n")):
        path = REPO / name / ".env"
        if not path.exists():
            path.write_text(key + extra, encoding="utf-8")
        elif read_env(path).get("INTERNAL_API_KEY", "").strip() != values["INTERNAL_API_KEY"].strip():
            stop(f"INTERNAL_API_KEY in {name}/.env is not the same as in backend/.env.")
    DB_ENV.write_text(
        "MYSQL_RANDOM_ROOT_PASSWORD=yes\nMYSQL_DATABASE=coderace\n"
        f"MYSQL_USER={values['DB_USER']}\nMYSQL_PASSWORD={values['DB_PASSWORD']}\n",
        encoding="utf-8")


def own_database():
    """True if backend/.env points to a MySQL that the user installed."""
    return read_env(REPO / "backend/.env").get("DB_PORT", "3306").strip() != str(DB_PORT)


def start_database():
    result = None
    if own_database():
        print("   using the MySQL server from backend/.env")
    elif docker("container", "inspect", DB_CONTAINER).returncode == 0:
        result = docker("start", DB_CONTAINER)
    else:
        print("   the first time MySQL is downloaded, please wait")
        schema = REPO / "backend/database/schema.sql"
        result = docker(
            "run", "--detach", "--name", DB_CONTAINER, "--env-file", str(DB_ENV),
            "--publish", f"127.0.0.1:{DB_PORT}:3306",
            "--volume", "coderace-mysql:/var/lib/mysql",
            "--mount", f"type=bind,source={schema},target=/docker-entrypoint-initdb.d/schema.sql,readonly",
            "mysql:8.4")
    if result and result.returncode != 0:
        stop(f"the database did not start:\n{result.stderr}")

    check = ("import sys; from sqlalchemy import text; from app.database import engine\n"
             "try:\n    c = engine.connect(); print(c.execute(text('SELECT COUNT(*) FROM matches')).scalar())\n"
             "except Exception as e: sys.exit('DENIED' if '1045' in str(e) else str(e)[:300])")
    last = ""
    for _ in range(90):
        ready = subprocess.run([str(PY), "-c", check], cwd=REPO / "backend",
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
        if ready.returncode == 0:
            break
        last = ready.stderr.strip()
        time.sleep(2)
    else:
        if "DENIED" in last:
            stop("the password in backend/.env does not match the database. The .env file was probably changed.")
        stop(f"the database does not answer:\n{last}")
    if subprocess.run([str(PY), "-m", "scripts.seed_problems"], cwd=REPO / "backend").returncode != 0:
        stop("the problems were not loaded into the database.")


def build_sandbox():
    built = docker("build", "--tag", "coderace-sandbox", str(REPO / "sandbox/docker"))
    if built.returncode != 0:
        stop(f"the sandbox image was not built:\n{built.stderr[-1500:]}")


def keep_awake(on):
    """Windows must not go to sleep while people play."""
    if os.name == "nt":
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)


def open_tunnel():
    """Start a Cloudflare Quick Tunnel in Docker and return its public address."""
    docker("rm", "--force", TUNNEL)
    network = [] if os.name == "nt" or sys.platform == "darwin" else ["--network", "host"]
    host = "127.0.0.1" if network else "host.docker.internal"
    started = docker("run", "--detach", "--name", TUNNEL, *network, "cloudflare/cloudflared:latest",
                     "tunnel", "--no-autoupdate", "--url", f"http://{host}:{GATEWAY_PORT}")
    if started.returncode != 0:
        stop(f"the Cloudflare tunnel did not start:\n{started.stderr}")
    text = ""
    for _ in range(60):
        logs = docker("logs", TUNNEL)
        text = logs.stdout + logs.stderr
        link = re.search(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com", text)
        if link and "Registered tunnel connection" in text:
            return link.group()
        if not tunnel_running():
            break
        time.sleep(1)
    stop(f"Cloudflare did not give a link. Check the internet and try again.\n{text[-1500:]}")


def tunnel_running():
    state = docker("inspect", "--format", "{{.State.Running}}", TUNNEL)
    return state.stdout.strip() == "true"


def show_link(link):
    print("\n" + "=" * 60)
    print(f"ONLINE. Send this link to the players:\n\n   {link}\n")
    print("If it does not open at once, wait a minute.")
    print("The link works only while this window is open, and it changes")
    print("after every start. Give it only to people you know.")
    print("=" * 60, flush=True)


def start_services():
    LOGS.mkdir(exist_ok=True)
    processes = []
    env = {**os.environ, "PYTHONUTF8": "1"}
    try:
        for name, folder, args, _, _ in SERVICES:
            log = open(LOGS / f"{name}.log", "w", encoding="utf-8")
            processes.append(subprocess.Popen(
                [str(PY), *args], cwd=REPO / folder, stdout=log, stderr=log, env=env))
        for (name, _, _, port, path), process in zip(SERVICES, processes):
            for _ in range(40):
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=12).close()
                    print(f"   {name}: running")
                    break
                except OSError:
                    if process.poll() is not None:
                        stop(f"{name} did not start, see logs/{name}.log")
                    time.sleep(1)
            else:
                stop(f"{name} does not answer, see logs/{name}.log")

        print("\nREADY. Site: http://localhost:5500")
        if ONLINE:
            print("Opening the site to the internet, please wait...", flush=True)
            keep_awake(True)
            show_link(open_tunnel())
        print("Keep this window open while you play. Press Ctrl+C to stop everything.")
        if "--no-browser" not in sys.argv:
            webbrowser.open("http://localhost:5500")
        while True:
            time.sleep(5)
            if ONLINE and not tunnel_running():
                print("\nThe tunnel stopped. Opening a new one...", flush=True)
                show_link(open_tunnel())
            for (name, *_), process in zip(SERVICES, processes):
                if process.poll() is not None:
                    stop(f"{name} stopped, see logs/{name}.log")
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        if ONLINE:
            docker("rm", "--force", TUNNEL)
            keep_awake(False)
        for process in processes:
            if process.poll() is None:
                process.terminate()
        if not own_database():
            docker("stop", DB_CONTAINER)


def main():
    steps = [("Checking Docker and ports", check_computer), ("Python packages", install_packages),
             ("Settings", write_settings), ("Database", start_database),
             ("Sandbox", build_sandbox), ("Starting the site", start_services)]
    for number, (title, action) in enumerate(steps, start=1):
        print(f"[{number}/{len(steps)}] {title}", flush=True)
        action()


if __name__ == "__main__":
    main()
