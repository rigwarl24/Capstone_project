import asyncio
import json
import sys
import time
from urllib.parse import urlencode

import httpx
import websockets

from test_disconnect import (
    API_URL,
    MATCH_START_TIMEOUT,
    PLAYERS,
    WS_URL,
    login,
    read_messages,
    wait_for_type,
)

RECONNECT_TIMEOUT = 3
MATCH_END_PADDING = 10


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

        sockets_by_player = {}
        for username, _ in PLAYERS:
            uri = f"{WS_URL}?{urlencode({'token': tokens[username]})}"
            websocket = await websockets.connect(uri, open_timeout=10)
            sockets.append(websocket)
            sockets_by_player[username] = websocket
            readers.append(asyncio.create_task(
                read_messages(username, websocket, queues[username], received)
            ))

        for username, _ in PLAYERS:
            await wait_for_type(queues[username], "connected", 10)
            await sockets_by_player[username].send(json.dumps({
                "type": "find_match",
                "data": {"game_mode": "speed_duel"},
            }))
            print(f"-> {username}: find_match (speed_duel)")

        match_starts = await asyncio.gather(*(
            wait_for_type(queues[username], "match_start", MATCH_START_TIMEOUT)
            for username, _ in PLAYERS
        ))
        match_id = match_starts[0].get("data", {}).get("match_id")
        if match_starts[1].get("data", {}).get("match_id") != match_id:
            raise AssertionError("Players received different match_start match_id values")

        jeremie = PLAYERS[0][0]
        louu = PLAYERS[1][0]
        jeremie_queue = queues[jeremie]
        for _ in range(2):
            await wait_for_type(jeremie_queue, "tick", MATCH_START_TIMEOUT)

        louu_socket = sockets_by_player[louu]
        transport = getattr(louu_socket, "transport", None)
        if transport is None:
            raise RuntimeError("WebSocket transport does not support abrupt abort")
        print(f"!! {louu}: aborting WebSocket transport")
        disconnected_at = time.monotonic()
        transport.abort()

        await wait_for_type(jeremie_queue, "opponent_connection_lost", 5)

        reconnect_in = RECONNECT_TIMEOUT - (time.monotonic() - disconnected_at)
        if reconnect_in <= 0:
            raise AssertionError("Reconnect deadline of 3 seconds elapsed")
        uri = f"{WS_URL}?{urlencode({'token': tokens[louu]})}"
        louu_socket = await websockets.connect(uri, open_timeout=reconnect_in)
        if time.monotonic() - disconnected_at >= RECONNECT_TIMEOUT:
            raise AssertionError("Louu_Mutumbi reconnected after the 3-second deadline")
        sockets.append(louu_socket)
        readers.append(asyncio.create_task(
            read_messages(louu, louu_socket, queues[louu], received)
        ))
        print(f"<- {louu}: reconnecting")

        await wait_for_type(queues[louu], "connected", 10)
        reconnected = await wait_for_type(queues[louu], "reconnected", 10)
        reconnected_data = reconnected.get("data", {})
        if reconnected_data.get("match_id") != match_id:
            raise AssertionError(
                f"Unexpected reconnected match_id: {reconnected_data.get('match_id')!r}"
            )
        remaining = reconnected_data.get("remaining")
        if not isinstance(remaining, int) or isinstance(remaining, bool):
            raise AssertionError(f"Invalid remaining time: {remaining!r}")

        opponent_reconnected = await wait_for_type(
            jeremie_queue,
            "opponent_reconnected",
            10,
        )
        if opponent_reconnected.get("data", {}).get("match_id") != match_id:
            raise AssertionError("Unexpected opponent_reconnected match_id")

        end_message = await wait_for_type(
            jeremie_queue,
            "match_end",
            match_starts[0]["data"]["duration_seconds"] + MATCH_END_PADDING,
        )
        end_data = end_message.get("data", {})
        if end_data.get("reason") == "opponent_disconnected":
            raise AssertionError("Match ended as opponent_disconnected after reconnect")

        reconnect_event_index = next(
            index for index, (_, username, message) in enumerate(received)
            if username == jeremie and message.get("type") == "opponent_reconnected"
        )
        end_event_index = next(
            index for index, (_, username, message) in enumerate(received)
            if username == jeremie and message.get("type") == "match_end"
        )
        if not any(
            username == jeremie and message.get("type") == "tick"
            for _, username, message in received[
                reconnect_event_index + 1:end_event_index
            ]
        ):
            raise AssertionError("Jeremie received no tick after opponent_reconnected")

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
        print("PASS: reconnected within the grace period and the match went on to its end.")
        return 0
    print("FAIL")
    return 1


if __name__ == "__main__":
    sys.exit(main())
