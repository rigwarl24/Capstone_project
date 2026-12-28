"""One public address for the online demo.

The gateway serves the site, forwards the public API calls to port 8000 and the WebSocket
to port 8002, and limits how often one visitor can call them. Only this program is opened
to the internet; internal endpoints (tests, match results) are never forwarded.
"""
import asyncio
import re
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import websockets
from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

API = "http://127.0.0.1:8000"
ENGINE = "ws://127.0.0.1:8002/ws"
SITE = Path(__file__).resolve().parent.parent / "frontend"

PUBLIC_CALLS = [  # everything else answers 404
    ("POST", re.compile(r"/api/auth/(login|register)")),
    ("GET", re.compile(r"/api/auth/me")),
    ("GET", re.compile(r"/api/leaderboard")),
    ("GET", re.compile(r"/api/users/[^/]+(/matches)?")),
]
MAX_BODY = 10_000          # bytes in one API request
MAX_MESSAGE = 400_000      # bytes in one WebSocket message (code has up to 50 000 characters)
MAX_PLAYERS = 120          # open WebSockets at the same time

# (number of calls, seconds) for one IP address. A whole class can share one address.
LIMITS = {
    "api": (600, 60),
    "register": (40, 600),
    "login": (100, 600),
    "ws": (120, 60),
}
FAILED_LOGINS = (8, 600)   # wrong passwords for one account from one address
MESSAGES = (100, 10)       # WebSocket messages from one player


class Limiter:
    """Remembers the time of the last calls for each key."""

    def __init__(self):
        self.calls: dict[tuple, deque] = defaultdict(deque)
        self.cleaned = time.monotonic()

    def _recent(self, key: tuple, seconds: int) -> deque:
        now = time.monotonic()
        if now - self.cleaned > 600:  # forget old visitors
            self.cleaned = now
            for old in [k for k, times in self.calls.items() if not times or now - times[-1] > 600]:
                del self.calls[old]
        times = self.calls[key]
        while times and now - times[0] > seconds:
            times.popleft()
        return times

    def full(self, key: tuple, limit: tuple[int, int]) -> bool:
        return len(self._recent(key, limit[1])) >= limit[0]

    def add(self, key: tuple):
        self.calls[key].append(time.monotonic())

    def allow(self, key: tuple, limit: tuple[int, int]) -> bool:
        if self.full(key, limit):
            return False
        self.add(key)
        return True


limiter = Limiter()
password_slots = asyncio.Semaphore(4)  # password hashing is slow on purpose
open_sockets = 0
client: httpx.AsyncClient


@asynccontextmanager
async def lifespan(app: FastAPI):
    global client
    async with httpx.AsyncClient(base_url=API, timeout=15, trust_env=False) as client:
        yield


app = FastAPI(title="CodeRace online demo", lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)


def visitor(connection) -> str:
    """The visitor's address. Cloudflare sets this header itself, a visitor cannot fake it."""
    return connection.headers.get("cf-connecting-ip") or connection.client.host


def too_many(text: str = "Too many requests. Please wait a little and try again.") -> JSONResponse:
    return JSONResponse({"detail": text}, status_code=429)


@app.middleware("http")
async def headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-Robots-Tag"] = "noindex"
    return response


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.api_route("/api/{path:path}", methods=["GET", "POST", "PATCH", "PUT", "DELETE"])
async def forward(request: Request, path: str):
    url = f"/api/{path}"
    if not any(request.method == method and rule.fullmatch(url) for method, rule in PUBLIC_CALLS):
        return JSONResponse({"detail": "Not Found"}, status_code=404)

    address = visitor(request)
    if not limiter.allow(("api", address), LIMITS["api"]):
        return too_many()

    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            return JSONResponse({"detail": "The request is too large"}, status_code=413)
    sent = {name: request.headers[name] for name in ("authorization", "content-type")
            if name in request.headers}

    async def call() -> httpx.Response:
        return await client.request(request.method, httpx.URL(url, query=request.url.query.encode()),
                                    content=bytes(body), headers=sent)

    try:
        if request.method == "GET":
            answer = await call()
        else:
            action = path.rsplit("/", 1)[-1]  # login or register
            if not limiter.allow((action, address), LIMITS[action]):
                return too_many()
            failed = None
            if action == "login":
                name = parse_qs(body.decode("utf-8", "replace")).get("username", [""])[0]
                failed = ("failed", address, name.strip().lower()[:255])
                if limiter.full(failed, FAILED_LOGINS):
                    return too_many("Too many wrong passwords. Try again in 10 minutes.")
            async with password_slots:
                answer = await call()
            if failed and answer.status_code == 401:
                limiter.add(failed)
    except httpx.HTTPError:
        return JSONResponse({"detail": "The server is not available. Please try again later."},
                            status_code=502)
    return Response(answer.content, answer.status_code,
                    media_type=answer.headers.get("content-type"))


@app.websocket("/ws")
async def play(browser: WebSocket, token: str = ""):
    global open_sockets
    if open_sockets >= MAX_PLAYERS or not limiter.allow(("ws", visitor(browser)), LIMITS["ws"]):
        await browser.close(code=1013)
        return
    open_sockets += 1
    try:
        await browser.accept()
        await connect_player(browser, token)
    finally:
        open_sockets -= 1


async def connect_player(browser: WebSocket, token: str):
    """Pass messages in both directions until one side closes the connection."""
    url = str(httpx.URL(ENGINE, params={"token": token}))
    try:
        engine = await websockets.connect(url, max_size=None, proxy=None, close_timeout=2)
    except (OSError, websockets.WebSocketException):
        await browser.close(code=1011)
        return

    async def to_engine():
        times: deque = deque()
        while True:
            message = await browser.receive_text()
            now = time.monotonic()
            times.append(now)
            while now - times[0] > MESSAGES[1]:
                times.popleft()
            if len(message) > MAX_MESSAGE or len(times) > MESSAGES[0]:
                return 1008
            await engine.send(message)

    async def to_browser():
        async for message in engine:
            await browser.send_text(message)

    tasks = [asyncio.create_task(to_engine()), asyncio.create_task(to_browser())]
    code = None
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            if task.exception() is None:
                code = task.result()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    if code is None:
        # The codes 4401 and 4409 have a meaning for the site, so they are passed on
        code = engine.close_code if (engine.close_code or 0) >= 4000 else 1011
    try:
        await browser.close(code=code)
    except (RuntimeError, WebSocketDisconnect):
        pass  # the browser has already closed the connection
    finally:
        await engine.close()


app.mount("/", StaticFiles(directory=SITE, html=True))
