import asyncio
import json
import os
import sys
import time
from pathlib import Path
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
SUBMIT_TIMEOUT = 20
POST_END_QUIET_PERIOD = 1.2
PROBLEMS_FILE = Path(__file__).resolve().parent.parent / "backend" / "database" / "problems.json"


def find_problem(events: list) -> dict:
    """The match gets a random problem: return its full data from problems.json."""
    slug = next(
        message["data"]["problem"]["slug"]
        for _, _, message in events
        if message.get("type") == "match_found"
    )
    problems = json.loads(PROBLEMS_FILE.read_text(encoding="utf-8"))
    return next(problem for problem in problems if problem["slug"] == slug)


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


async def read_messages(username: str, websocket, queue: asyncio.Queue, events: list):
    try:
        async for raw_message in websocket:
            received_at = time.monotonic()
            message = json.loads(raw_message)
            events.append((received_at, username, message))
            queue.put_nowait((received_at, message))
            print(f"<- {username}: {json.dumps(message, ensure_ascii=False)}")
    except ConnectionClosed:
        pass


async def wait_for_type(queue: asyncio.Queue, message_type: str, timeout: float):
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f"Timed out waiting for {message_type}")
        received_at, message = await asyncio.wait_for(queue.get(), remaining)
        if message.get("type") == "error":
            raise RuntimeError(f"Server returned error: {message}")
        if message.get("type") == message_type:
            return received_at, message


async def wait_for_next_tick(
    queue: asyncio.Queue,
    after: float,
    timeout: float,
):
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Match did not continue after wrong submission")
        received_at, message = await asyncio.wait_for(queue.get(), remaining)
        if received_at <= after:
            continue
        if message.get("type") in {"match_end", "submit_result"}:
            raise AssertionError(
                f"Unexpected {message.get('type')} before the next tick: {message}"
            )
        if message.get("type") == "tick":
            return


def verify_result(message: dict, match_id: int, verdict: str):
    data = message.get("data", {})
    if data.get("match_id") != match_id:
        raise AssertionError(
            f"Expected match_id={match_id}, got {data.get('match_id')!r}"
        )
    if data.get("verdict") != verdict:
        raise AssertionError(
            f"Expected verdict={verdict!r}, got {data.get('verdict')!r}"
        )
    if "code" in data or "tests" in data:
        raise AssertionError(f"Submission response leaked code or test details: {data}")


async def run_test() -> bool:
    for username, password in PLAYERS:
        if not password:
            variable = "JEREMIE" if username == PLAYERS[0][0] else "LOUU"
            raise RuntimeError(f"Set REALTIME_TEST_{variable}_PASSWORD")

    sockets = {}
    readers = []
    events = []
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
                read_messages(username, websocket, queues[username], events)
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
        match_id = match_starts[0][1].get("data", {}).get("match_id")
        if match_starts[1][1].get("data", {}).get("match_id") != match_id:
            raise AssertionError("Players received different match_id values")

        problem = find_problem(events)
        jeremie = PLAYERS[0][0]
        louu = PLAYERS[1][0]
        await sockets[louu].send(json.dumps({
            "type": "submit", "data": {"code": problem["starter_code"]},
        }))
        print(f"-> {louu}: submit (wrong answer)")
        _, wrong_result = await wait_for_type(
            queues[louu], "submit_result", SUBMIT_TIMEOUT)
        verify_result(wrong_result, match_id, "wrong_answer")
        if any(
            username == jeremie and message.get("type") == "submit_result"
            for _, username, message in events
        ):
            raise AssertionError("Jeremie received Louu's private submit_result")
        wrong_result_at = time.monotonic()
        await wait_for_next_tick(queues[jeremie], wrong_result_at, 2)

        await sockets[jeremie].send(json.dumps({
            "type": "submit",
            "data": {"code": problem["reference_solution"]},
        }))
        print(f"-> {jeremie}: submit (accepted)")
        _, accepted_result = await wait_for_type(
            queues[jeremie], "submit_result", SUBMIT_TIMEOUT)
        verify_result(accepted_result, match_id, "accepted")
        if any(
            username == louu
            and message.get("type") == "submit_result"
            and message.get("data", {}).get("verdict") == "accepted"
            for _, username, message in events
        ):
            raise AssertionError("Louu received Jeremie's accepted submit_result")

        match_ends = await asyncio.gather(*(
            wait_for_type(queues[username], "match_end", SUBMIT_TIMEOUT)
            for username, _ in PLAYERS
        ))
        end_times = {
            username: received_at
            for username, (received_at, _) in zip((jeremie, louu), match_ends)
        }
        for username, (_, message) in zip((jeremie, louu), match_ends):
            data = message.get("data", {})
            if data.get("reason") != "solved" or data.get("winner") != jeremie:
                raise AssertionError(
                    f"{username} received unexpected match_end data: {data}"
                )

        await asyncio.sleep(POST_END_QUIET_PERIOD)
        if any(
            message.get("type") == "tick"
            and received_at > end_times[username]
            for received_at, username, message in events
            if username in end_times
        ):
            raise AssertionError("A tick was received after match_end")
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
            "PASS: wrong result is private, accepted submission wins, "
            "no tick after match_end."
        )
        return 0
    print("FAIL")
    return 1


if __name__ == "__main__":
    sys.exit(main())
