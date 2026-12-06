import asyncio
import json
import os
import sys
import time
from urllib.parse import urlencode

import httpx
import websockets
from websockets.exceptions import ConnectionClosed


API_URL = os.getenv("REALTIME_API_URL", "http://127.0.0.1:8000").rstrip("/")
WS_URL = os.getenv("REALTIME_WS_URL", "ws://127.0.0.1:8002/ws")
PLAYERS = (
    ("Jeremie_Boyoma", os.getenv("REALTIME_TEST_JEREMIE_PASSWORD")),
    ("Louu_Mutumbi", os.getenv("REALTIME_TEST_LOUU_PASSWORD")),
)
MATCH_START_TIMEOUT = 30
MATCH_END_TIMEOUT = 5
POST_END_QUIET_PERIOD = 1.2


async def login(client: httpx.AsyncClient, username: str, password: str) -> str:
    response = await client.post(
        f"{API_URL}/api/auth/login",
        data={"username": username, "password": password},
    )
    response.raise_for_status()
    token = response.json().get("access_token")
    if not token:
        raise RuntimeError(f"Login for {username} returned no access_token")
    return token


async def read_messages(username: str, websocket, queue: asyncio.Queue):
    try:
        async for raw_message in websocket:
            message = json.loads(raw_message)
            queue.put_nowait(message)
            print(f"<- {username}: {json.dumps(message, ensure_ascii=False)}")
    except ConnectionClosed:
        pass


async def wait_for_type(queue: asyncio.Queue, message_type: str, timeout: float):
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f"Timed out waiting for {message_type}")
        message = await asyncio.wait_for(queue.get(), remaining)
        if message.get("type") == "error":
            raise RuntimeError(f"Server returned error: {message}")
        if message.get("type") == message_type:
            return message


async def ensure_no_ticks(queue: asyncio.Queue, username: str, timeout: float):
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        try:
            message = await asyncio.wait_for(queue.get(), remaining)
        except asyncio.TimeoutError:
            return
        if message.get("type") == "tick":
            raise AssertionError(f"{username} received a tick after match_end: {message}")


async def run_test() -> bool:
    for username, password in PLAYERS:
        if not password:
            variable = "JEREMIE" if username == PLAYERS[0][0] else "LOUU"
            raise RuntimeError(f"Set REALTIME_TEST_{variable}_PASSWORD")

    sockets = {}
    readers = []
    queues = {username: asyncio.Queue() for username, _ in PLAYERS}

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            tokens = {
                username: await login(client, username, password)
                for username, password in PLAYERS
            }

        for username, _ in PLAYERS:
            uri = f"{WS_URL}?{urlencode({'token': tokens[username]})}"
            websocket = await websockets.connect(uri, open_timeout=10)
            sockets[username] = websocket
            readers.append(asyncio.create_task(
                read_messages(username, websocket, queues[username])
            ))

        for username, _ in PLAYERS:
            await wait_for_type(queues[username], "connected", 10)
            await sockets[username].send(
                json.dumps({"type": "find_match", "data": {"game_mode": "speed_duel"}})
            )
            print(f"-> {username}: find_match (speed_duel)")

        await asyncio.gather(*(
            wait_for_type(queues[username], "match_start", MATCH_START_TIMEOUT)
            for username, _ in PLAYERS
        ))

        jeremie = PLAYERS[0][0]
        louu = PLAYERS[1][0]
        for _ in range(2):
            await wait_for_type(queues[jeremie], "tick", MATCH_START_TIMEOUT)

        await sockets[louu].send(json.dumps({"type": "forfeit", "data": {}}))
        print(f"-> {louu}: forfeit")

        end_messages = await asyncio.gather(*(
            wait_for_type(queues[username], "match_end", MATCH_END_TIMEOUT)
            for username, _ in PLAYERS
        ))
        for username, message in zip((jeremie, louu), end_messages):
            data = message.get("data", {})
            if data.get("reason") != "forfeit":
                raise AssertionError(
                    f"{username} expected reason='forfeit', got {data.get('reason')!r}"
                )
            if data.get("winner") != jeremie:
                raise AssertionError(
                    f"{username} expected winner={jeremie!r}, got {data.get('winner')!r}"
                )

        await asyncio.gather(*(
            ensure_no_ticks(queues[username], username, POST_END_QUIET_PERIOD)
            for username, _ in PLAYERS
        ))
        return True
    finally:
        for websocket in sockets.values():
            await websocket.close()
        for reader in readers:
            if not reader.done():
                reader.cancel()
        if readers:
            await asyncio.gather(*readers, return_exceptions=True)


def main() -> int:
    try:
        passed = asyncio.run(run_test())
    except Exception as error:
        print(f"FAIL: {type(error).__name__}: {error}")
        return 1
    if passed:
        print(
            "PASS: les deux joueurs ont reçu forfeit avec Jeremie gagnant; "
            "aucun tick après match_end."
        )
        return 0
    print("FAIL")
    return 1


if __name__ == "__main__":
    sys.exit(main())
