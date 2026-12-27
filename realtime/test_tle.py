import asyncio
import json
import sys
import time
from urllib.parse import urlencode

import httpx
import websockets

from test_submit import (
    API_URL,
    MATCH_START_TIMEOUT,
    PLAYERS,
    WS_URL,
    find_problem,
    login,
    read_messages,
    wait_for_type,
)

SUBMIT_TIMEOUT = 30
INFINITE_LOOP = "def {name}(*args):\n    while True:\n        pass"


async def run_test() -> bool:
    for username, password in PLAYERS:
        if not password:
            raise RuntimeError("Test password is missing (REALTIME_TEST_... variables)")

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

        jeremie = PLAYERS[0][0]
        code = INFINITE_LOOP.format(name=find_problem(events)["function_name"])
        await sockets[jeremie].send(json.dumps({
            "type": "submit", "data": {"code": code},
        }))
        print(f"-> {jeremie}: submit (while True)")
        sent_at = time.monotonic()

        received_at, result = await wait_for_type(
            queues[jeremie], "submit_result", SUBMIT_TIMEOUT)
        data = result.get("data", {})
        print(f"Verdict received after {received_at - sent_at:.1f} s : {data.get('verdict')}")

        if data.get("match_id") != match_id:
            raise AssertionError(f"Unexpected match_id: {data.get('match_id')!r}")
        if data.get("verdict") != "time_limit_exceeded":
            raise AssertionError(f"Unexpected verdict: {data.get('verdict')!r}")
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
        print("PASS: while True: gave time_limit_exceeded in a real duel.")
        return 0
    print("FAIL")
    return 1


if __name__ == "__main__":
    sys.exit(main())
