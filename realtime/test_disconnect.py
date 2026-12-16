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
    (
        "Jeremie_Boyoma",
        os.getenv("REALTIME_TEST_JEREMIE_PASSWORD"),
    ),
    (
        "Louu_Mutumbi",
        os.getenv("REALTIME_TEST_LOUU_PASSWORD"),
    ),
)
MATCH_START_TIMEOUT = 30
GRACE_PERIOD = 10
MATCH_END_TIMEOUT = GRACE_PERIOD + 5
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


async def read_messages(username: str, websocket, queue: asyncio.Queue, received):
    try:
        async for raw_message in websocket:
            message = json.loads(raw_message)
            received.append((time.monotonic(), username, message))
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


async def run_test() -> bool:
    for username, password in PLAYERS:
        if not password:
            raise RuntimeError(
                f"Set REALTIME_TEST_{'JEREMIE' if username == PLAYERS[0][0] else 'LOUU'}_PASSWORD"
            )

    sockets = []
    readers = []
    received = []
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
            sockets.append(websocket)
            readers.append(asyncio.create_task(
                read_messages(username, websocket, queues[username], received)
            ))

        for username, _ in PLAYERS:
            await wait_for_type(queues[username], "connected", 10)
            await sockets[[name for name, _ in PLAYERS].index(username)].send(
                json.dumps({"type": "find_match", "data": {"game_mode": "speed_duel"}})
            )
            print(f"-> {username}: find_match (speed_duel)")

        await asyncio.gather(*(
            wait_for_type(queues[username], "match_start", MATCH_START_TIMEOUT)
            for username, _ in PLAYERS
        ))

        jeremie_queue = queues[PLAYERS[0][0]]
        for _ in range(2):
            await wait_for_type(jeremie_queue, "tick", MATCH_START_TIMEOUT)

        louu_socket = sockets[1]
        transport = getattr(louu_socket, "transport", None)
        if transport is None:
            raise RuntimeError("WebSocket transport does not support abrupt abort")
        print("!! Louu_Mutumbi: aborting WebSocket transport")
        transport.abort()
        disconnected_at = time.monotonic()

        await wait_for_type(
            jeremie_queue,
            "opponent_connection_lost",
            5,
        )
        end_message = await wait_for_type(
            jeremie_queue,
            "match_end",
            MATCH_END_TIMEOUT,
        )
        end_received_at = time.monotonic()
        end_data = end_message.get("data", {})
        end_reason = end_data.get("reason")
        if end_reason != "opponent_disconnected":
            raise AssertionError(
                f"Expected opponent_disconnected, received {end_reason!r}"
            )
        expected_winner = PLAYERS[0][0]
        if end_data.get("winner") != expected_winner:
            raise AssertionError(
                f"Expected winner={expected_winner!r}, "
                f"received {end_data.get('winner')!r}"
            )
        elapsed = end_received_at - disconnected_at
        if elapsed < GRACE_PERIOD - 1:
            raise AssertionError("match_end arrived before the grace period elapsed")
        if elapsed >= GRACE_PERIOD + 5:
            raise AssertionError("match_end arrived after the grace-period deadline")

        quiet_deadline = time.monotonic() + POST_END_QUIET_PERIOD
        while True:
            remaining = quiet_deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                message = await asyncio.wait_for(jeremie_queue.get(), remaining)
            except asyncio.TimeoutError:
                break
            if message.get("type") in {"tick", "match_end"}:
                raise AssertionError(
                    f"Unexpected {message.get('type')} after match_end: {message}"
                )

        return True
    finally:
        for websocket in sockets:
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
            "PASS: opponent_disconnected après le délai de grâce avec le joueur "
            "connecté gagnant; aucune fin de match ni aucun tick en double."
        )
        return 0
    print("FAIL")
    return 1


if __name__ == "__main__":
    sys.exit(main())
