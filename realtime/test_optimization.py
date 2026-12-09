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
MATCH_END_TIMEOUT_PADDING = 8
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


def make_accepted_code(runtime_ms: int, memory_kb: int) -> str:
    return (
        f"# runtime_ms={runtime_ms}\n"
        f"# memory_kb={memory_kb}\n"
        "def two_sum(nums, target):\n"
        "    return [0, 1]\n"
    )


async def open_match(tokens: dict[str, str]):
    sockets = {}
    readers = []
    events = []
    queues = {username: asyncio.Queue() for username, _ in PLAYERS}

    try:
        for username, _ in PLAYERS:
            uri = f"{WS_URL}?{urlencode({'token': tokens[username]})}"
            websocket = await websockets.connect(uri, open_timeout=10)
            sockets[username] = websocket
            readers.append(asyncio.create_task(
                read_messages(username, websocket, queues[username], events)
            ))

        for username, _ in PLAYERS:
            await wait_for_type(queues[username], "connected", 10)
            await sockets[username].send(json.dumps({
                "type": "find_match",
                "data": {"game_mode": "optimization"},
            }))
            print(f"-> {username}: find_match (optimization)")

        match_found = await asyncio.gather(*(
            wait_for_type(queues[username], "match_found", MATCH_START_TIMEOUT)
            for username, _ in PLAYERS
        ))
        match_data = match_found[0][1].get("data", {})
        match_id = match_data.get("match_id")
        duration = match_data.get("duration_seconds")
        if match_found[1][1].get("data", {}).get("match_id") != match_id:
            raise AssertionError("Players received different match_id values")
        if match_data.get("game_mode") != "optimization":
            raise AssertionError(
                f"Expected optimization match, got {match_data.get('game_mode')!r}"
            )

        starts = await asyncio.gather(*(
            wait_for_type(queues[username], "match_start", MATCH_START_TIMEOUT)
            for username, _ in PLAYERS
        ))
        if any(start[1].get("data", {}).get("match_id") != match_id for start in starts):
            raise AssertionError("Players received different match_start match_id values")
        return sockets, readers, events, queues, match_id, duration, starts[0][0]
    except Exception:
        for websocket in sockets.values():
            await websocket.close()
        for reader in readers:
            if not reader.done():
                reader.cancel()
        if readers:
            await asyncio.gather(*readers, return_exceptions=True)
        raise


async def close_match(sockets: dict, readers: list):
    for websocket in sockets.values():
        await websocket.close()
    for reader in readers:
        if not reader.done():
            reader.cancel()
    if readers:
        await asyncio.gather(*readers, return_exceptions=True)


def check_submit_result(message: dict, match_id: int):
    data = message.get("data", {})
    if data.get("match_id") != match_id or data.get("verdict") != "accepted":
        raise AssertionError(f"Expected accepted result for match {match_id}: {data}")


def check_match_end(
    message: dict,
    match_id: int,
    reason: str,
    winner: str | None,
    metrics: dict,
):
    data = message.get("data", {})
    if data.get("match_id") != match_id:
        raise AssertionError(f"Unexpected match_id in match_end: {data}")
    if data.get("reason") != reason or data.get("winner") != winner:
        raise AssertionError(f"Unexpected match_end outcome: {data}")
    if data.get("optimization_results") != metrics:
        raise AssertionError(
            f"Expected optimization_results={metrics!r}, got "
            f"{data.get('optimization_results')!r}"
        )


async def check_no_ticks_after_end(
    events: list, end_times: dict[str, float], timeout: float = POST_END_QUIET_PERIOD,
):
    await asyncio.sleep(timeout)
    if any(
        username in end_times
        and message.get("type") == "tick"
        and received_at > end_times[username]
        for received_at, username, message in events
    ):
        raise AssertionError("A tick was received after match_end")


async def run_two_accepted_case(
    tokens: dict[str, str],
    first_metrics: tuple[int, int],
    second_metrics: tuple[int, int],
    expected_winner: str,
    label: str,
):
    sockets, readers, events, queues, match_id, _, _ = await open_match(tokens)
    jeremie, louu = PLAYERS[0][0], PLAYERS[1][0]
    first_player = jeremie
    second_player = louu
    metrics_by_player = {
        first_player: first_metrics,
        second_player: second_metrics,
    }

    try:
        await sockets[first_player].send(json.dumps({
            "type": "submit",
            "data": {"code": make_accepted_code(*metrics_by_player[first_player])},
        }))
        print(f"-> {first_player}: submit accepted ({label}, première solution)")
        _, first_result = await wait_for_type(
            queues[first_player], "submit_result", 10)
        check_submit_result(first_result, match_id)
        if any(
            message.get("type") == "match_end"
            for _, _, message in events
        ):
            raise AssertionError("Optimization match ended after only one accepted solution")

        await sockets[second_player].send(json.dumps({
            "type": "submit",
            "data": {"code": make_accepted_code(*metrics_by_player[second_player])},
        }))
        print(f"-> {second_player}: submit accepted ({label}, seconde solution)")
        _, second_result = await wait_for_type(
            queues[second_player], "submit_result", 10)
        check_submit_result(second_result, match_id)

        ends = await asyncio.gather(*(
            wait_for_type(queues[username], "match_end", 10)
            for username, _ in PLAYERS
        ))
        metric_payload = {
            username: {
                "runtime_ms": metrics_by_player[username][0],
                "memory_kb": metrics_by_player[username][1],
            }
            for username, _ in PLAYERS
        }
        end_times = {}
        for username, (received_at, message) in zip(
            (jeremie, louu), ends,
        ):
            check_match_end(message, match_id, "solved", expected_winner, metric_payload)
            end_times[username] = received_at
        await check_no_ticks_after_end(events, end_times)
        print(f"PASS: {label}; winner={expected_winner}")
    finally:
        await close_match(sockets, readers)


async def run_single_accepted_timeout_case(tokens: dict[str, str]):
    sockets, readers, events, queues, match_id, duration, match_start_at = (
        await open_match(tokens)
    )
    jeremie, louu = PLAYERS[0][0], PLAYERS[1][0]
    accepted_metrics = (15, 700)

    try:
        await sockets[jeremie].send(json.dumps({
            "type": "submit",
            "data": {"code": make_accepted_code(*accepted_metrics)},
        }))
        print("-> Jeremie_Boyoma: submit accepted (timeout case)")
        _, submit_result = await wait_for_type(
            queues[jeremie], "submit_result", 10)
        check_submit_result(submit_result, match_id)

        ends = await asyncio.gather(*(
            wait_for_type(
                queues[username],
                "match_end",
                duration + MATCH_END_TIMEOUT_PADDING,
            )
            for username, _ in PLAYERS
        ))
        metric_payload = {
            jeremie: {
                "runtime_ms": accepted_metrics[0],
                "memory_kb": accepted_metrics[1],
            },
            louu: {"runtime_ms": None, "memory_kb": None},
        }
        end_times = {}
        for username, (received_at, message) in zip((jeremie, louu), ends):
            check_match_end(message, match_id, "timeout", jeremie, metric_payload)
            end_times[username] = received_at
        elapsed = ends[0][0] - match_start_at
        if elapsed < duration - 0.5:
            raise AssertionError(
                f"Optimization match ended early after {elapsed:.2f}s "
                f"(duration {duration}s)"
            )
        await check_no_ticks_after_end(events, end_times)
        print(f"PASS: single accepted solution wins at timeout; elapsed={elapsed:.2f}s")
    finally:
        await close_match(sockets, readers)


async def run_best_submission_case(tokens: dict[str, str]):
    sockets, readers, events, queues, match_id, _, _ = await open_match(tokens)
    jeremie, louu = PLAYERS[0][0], PLAYERS[1][0]
    best_metrics = (10, 900)
    worse_metrics = (30, 200)
    louu_metrics = (20, 400)

    try:
        for metrics in (best_metrics, worse_metrics):
            await sockets[jeremie].send(json.dumps({
                "type": "submit",
                "data": {"code": make_accepted_code(*metrics)},
            }))
            _, result = await wait_for_type(
                queues[jeremie], "submit_result", 10)
            check_submit_result(result, match_id)
            if metrics == best_metrics:
                await asyncio.sleep(2.05)

        await sockets[louu].send(json.dumps({
            "type": "submit",
            "data": {"code": make_accepted_code(*louu_metrics)},
        }))
        _, result = await wait_for_type(queues[louu], "submit_result", 10)
        check_submit_result(result, match_id)

        ends = await asyncio.gather(*(
            wait_for_type(queues[username], "match_end", 10)
            for username, _ in PLAYERS
        ))
        metric_payload = {
            jeremie: {
                "runtime_ms": best_metrics[0],
                "memory_kb": best_metrics[1],
            },
            louu: {
                "runtime_ms": louu_metrics[0],
                "memory_kb": louu_metrics[1],
            },
        }
        end_times = {}
        for username, (received_at, message) in zip((jeremie, louu), ends):
            check_match_end(message, match_id, "solved", jeremie, metric_payload)
            end_times[username] = received_at
        await check_no_ticks_after_end(events, end_times)
        print("PASS: meilleure soumission acceptée conservée par joueur")
    finally:
        await close_match(sockets, readers)


async def run_test() -> bool:
    for username, password in PLAYERS:
        if not password:
            variable = "JEREMIE" if username == PLAYERS[0][0] else "LOUU"
            raise RuntimeError(f"Set REALTIME_TEST_{variable}_PASSWORD")

    async with httpx.AsyncClient(timeout=10) as client:
        tokens = {
            username: await login(client, username, password)
            for username, password in PLAYERS
        }

    await run_two_accepted_case(
        tokens,
        first_metrics=(25, 300),
        second_metrics=(12, 700),
        expected_winner=PLAYERS[1][0],
        label="runtime le plus faible",
    )
    await run_two_accepted_case(
        tokens,
        first_metrics=(12, 700),
        second_metrics=(12, 450),
        expected_winner=PLAYERS[1][0],
        label="égalité runtime, meilleure mémoire",
    )
    await run_two_accepted_case(
        tokens,
        first_metrics=(12, 450),
        second_metrics=(12, 450),
        expected_winner=PLAYERS[0][0],
        label="égalité runtime et mémoire, première solution acceptée",
    )
    await run_best_submission_case(tokens)
    await run_single_accepted_timeout_case(tokens)
    return True


def main() -> int:
    try:
        passed = asyncio.run(run_test())
    except Exception as error:
        print(f"FAIL: {type(error).__name__}: {error}")
        return 1
    if passed:
        print(
            "PASS: Optimization Battle; runtime, mémoire, timeout avec un seul "
            "joueur accepté et arrêt des ticks vérifiés."
        )
        return 0
    print("FAIL")
    return 1


if __name__ == "__main__":
    sys.exit(main())
