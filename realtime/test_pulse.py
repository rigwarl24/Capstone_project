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
PROGRESS_TIMEOUT = 5
POST_BURST_QUIET_PERIOD = 0.65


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


async def ensure_no_progress(queue: asyncio.Queue, username: str, timeout: float):
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        try:
            message = await asyncio.wait_for(queue.get(), remaining)
        except asyncio.TimeoutError:
            return
        if message.get("type") == "error":
            raise RuntimeError(f"{username} received an error: {message}")
        if message.get("type") == "opponent_progress":
            raise AssertionError(
                f"Unexpected extra opponent_progress for {username}: {message}"
            )


def check_progress(message: dict, match_id: int, chars: int):
    data = message.get("data", {})
    if data.get("match_id") != match_id:
        raise AssertionError(
            f"Expected match_id={match_id}, got {data.get('match_id')!r}"
        )
    if data.get("chars") != chars:
        raise AssertionError(f"Expected chars={chars}, got {data.get('chars')!r}")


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

        match_starts = await asyncio.gather(*(
            wait_for_type(queues[username], "match_start", MATCH_START_TIMEOUT)
            for username, _ in PLAYERS
        ))
        match_id = match_starts[0].get("data", {}).get("match_id")
        if match_starts[1].get("data", {}).get("match_id") != match_id:
            raise AssertionError("Players received different match_id values")

        jeremie = PLAYERS[0][0]
        louu = PLAYERS[1][0]
        await sockets[jeremie].send(json.dumps({
            "type": "code_pulse", "data": {"chars": 42},
        }))
        print(f"-> {jeremie}: code_pulse (42)")
        first_progress = await wait_for_type(
            queues[louu], "opponent_progress", PROGRESS_TIMEOUT)
        check_progress(first_progress, match_id, 42)

        await asyncio.sleep(0.55)
        burst_chars = (43, 44, 45)
        burst_started = time.monotonic()
        for chars in burst_chars:
            await sockets[jeremie].send(json.dumps({
                "type": "code_pulse", "data": {"chars": chars},
            }))
            print(f"-> {jeremie}: code_pulse ({chars})")
        if time.monotonic() - burst_started >= 0.5:
            raise AssertionError("The three test pulses were not sent within 0.5 seconds")

        burst_progress = await wait_for_type(
            queues[louu], "opponent_progress", PROGRESS_TIMEOUT)
        check_progress(burst_progress, match_id, burst_chars[0])

        await asyncio.gather(*(
            ensure_no_progress(queues[username], username, POST_BURST_QUIET_PERIOD)
            for username, _ in PLAYERS
        ))
        # Finish the match, otherwise it would block the next test
        await sockets[PLAYERS[0][0]].send(json.dumps({"type": "forfeit", "data": {}}))
        await wait_for_type(queues[PLAYERS[0][0]], "match_end", 5)
        await asyncio.sleep(1)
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
            "PASS: opponent_progress is sent only to the opponent; "
            "a burst of 3 pulses is limited to one relay."
        )
        return 0
    print("FAIL")
    return 1


if __name__ == "__main__":
    sys.exit(main())
