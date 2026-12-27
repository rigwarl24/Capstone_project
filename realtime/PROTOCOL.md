# Real-time engine protocol

This document describes the behaviour currently implemented in `realtime/`.
Messages are JSON objects that always contain `type` and `data`.

## Connection and authentication

1. Get a token from the API on port `8000`:

   ```http
   POST http://127.0.0.1:8000/api/auth/login
   Content-Type: application/x-www-form-urlencoded

   username=<username>&password=<password>
   ```

   The login response must contain `access_token`.
2. Open the WebSocket, passing this token in the query string:

   ```text
   ws://127.0.0.1:8002/ws?token=<access_token>
   ```

   The browser does not send an authorization header in the flow used here; the
   engine validates the token with the API.
3. If validation fails, the server sends
   `{"type":"error","data":{"reason":"authentication failed"}}`, then closes the
   connection with code `4401`.

`4401` is the only close code explicitly defined by the engine. When a new
connection from the same player replaces the old one, the manager closes the old
connection without an application code. Network closures and closures started by
the client have no other fixed code in this codebase.

## General format

All application messages have this form:

```json
{"type":"...", "data":{}}
```

The client must send JSON objects. Malformed JSON produces an `error` message
with `reason: "invalid JSON"`. A message that is not a JSON object is ignored.

## Messages sent by the client

| `type` | `data` format | Example | Responses or errors |
|---|---|---|---|
| `find_match` | `{"game_mode": "<mode>"}`. `game_mode` is optional; default: `speed_duel`. Accepted values: `speed_duel`, `bug_hunt`, `optimization`. | `{"type":"find_match","data":{"game_mode":"speed_duel"}}` | Replies `queued`, then `match_found` if a pair is created. `error` with `already in match`, `unknown game_mode` or `already in queue` as appropriate. |
| `cancel_queue` | No data used; send `{}`. | `{"type":"cancel_queue","data":{}}` | Replies `queue_cancelled`, even if the player was not in the queue. |
| `code_pulse` | `{"chars": <integer from 0 to 100000 inclusive>}`. Booleans are not treated as valid integers. | `{"type":"code_pulse","data":{"chars":42}}` | If the player has no room, the message is silently ignored. Otherwise, `error` with `invalid chars` if `chars` is invalid. Pulses sent too close together are ignored without an error. |
| `submit` | `{"code": "<non-empty text of 1 to 50000 characters>"}`. Strings made only of spaces are rejected. | `{"type":"submit","data":{"code":"def two_sum(nums, target):\n    return [0, 1]"}}` | `error` with `not in match`, `invalid code`, `match not running` or `too many submissions`. A valid submission triggers a private `submit_result`. |
| `forfeit` | No data used; send `{}`. | `{"type":"forfeit","data":{}}` | `error` with `not in match` if the player has no room. A forfeit is accepted during the countdown and during the match: the player who forfeits loses, the opponent wins and the match ends with `reason: "forfeit"`. After the end, forfeit does nothing. |
| `test_result` | Not implemented. | — | The test result is already returned by the submission, in the `submit_result` message. |

For other unhandled types, the server also replies `error` with
`reason: "unhandled: <type>"`.

## Messages sent by the server

| `type` | Exact `data` format | Example | When it is sent |
|---|---|---|---|
| `connected` | `{"username": string, "elo": int, "rank_tier": string}` | `{"type":"connected","data":{"username":"Jeremie_Boyoma","elo":1000,"rank_tier":"Bronze"}}` | After the token is validated and the connection is registered. |
| `queued` | `{"game_mode": string, "queue_size": int}` | `{"type":"queued","data":{"game_mode":"speed_duel","queue_size":1}}` | After the player is added to the queue. |
| `queue_cancelled` | `{}` | `{"type":"queue_cancelled","data":{}}` | After `cancel_queue` is received. |
| `match_found` | `{"match_id": int, "game_mode": string, "duration_seconds": int, "opponent": {"username": string, "elo": int}, "problem": object}` | See the full JSON example below. | Sent to both paired players. `problem` is passed on as received from the problems API; the example below uses the sub-fields seen in test output, but the real-time engine does not define their schema. |
| `countdown` | `{"match_id": int, "seconds": int}` | `{"type":"countdown","data":{"match_id":12,"seconds":3}}` | Once per second during the countdown: `3`, `2`, then `1`. |
| `match_start` | `{"match_id": int, "duration_seconds": int}` | `{"type":"match_start","data":{"match_id":12,"duration_seconds":20}}` | When the timer starts, after the countdown. |
| `tick` | `{"match_id": int, "remaining": int}` | `{"type":"tick","data":{"match_id":12,"remaining":20}}` | Sent about once per second while the match is not over. `remaining` is rounded up. |
| `opponent_progress` | `{"match_id": int, "chars": int}` | `{"type":"opponent_progress","data":{"match_id":12,"chars":42}}` | Sent only to the opponent when a valid `code_pulse` is relayed during the match. |
| `opponent_connection_lost` | `{"match_id": int, "seconds": int}` | `{"type":"opponent_connection_lost","data":{"match_id":12,"seconds":10}}` | Sent to the opponent on a disconnection; `seconds` is the grace period left for the player to come back. |
| `opponent_reconnected` | `{"match_id": int}` | `{"type":"opponent_reconnected","data":{"match_id":12}}` | Sent to the opponent when the player returns before the grace period ends. |
| `reconnected` | `{"match_id": int, "remaining": int}` | `{"type":"reconnected","data":{"match_id":12,"remaining":8}}` | Sent to the returning player, with the current time left (rounded up). |
| `submit_result` | `{"match_id": int, "verdict": string, "passed": int, "total": int, "message": string}` | `{"type":"submit_result","data":{"match_id":12,"verdict":"wrong_answer","passed":0,"total":2,"message":"Wrong answer"}}` | Sent only to the player who submitted, after the judge replies. Expected verdicts: `accepted`, `wrong_answer`, `compile_error`, `runtime_error`, `time_limit_exceeded`, `memory_limit_exceeded`, `output_limit_exceeded`, `internal_error`. If the judge is unavailable: `internal_error`, `passed: 0`, `total: 0`, `message: "judge unavailable"`. |
| `opponent_result` | `{"match_id": int, "passed": int, "total": int}` | `{"type":"opponent_result","data":{"match_id":12,"passed":1,"total":2}}` | Sent to the opponent after a judged submission, without the code. |
| `match_end` | `{"match_id": int, "reason": string, "winner"?: string, "optimization_results"?: {"<username>": {"runtime_ms": number\|null, "memory_kb": number\|null}}}` | Standard mode: `{"type":"match_end","data":{"match_id":12,"reason":"solved","winner":"Jeremie_Boyoma"}}`. Optimization: `{"type":"match_end","data":{"match_id":12,"reason":"solved","winner":"Louu_Mutumbi","optimization_results":{"Jeremie_Boyoma":{"runtime_ms":25,"memory_kb":300},"Louu_Mutumbi":{"runtime_ms":12,"memory_kb":700}}}}` | Sent to both players when the match ends. In `optimization` mode, `optimization_results` has one entry per player; the metrics are `null` if that player had no accepted submission. On expiry, `reason` stays `timeout`; `winner` may be present if only one player has an accepted solution. |
| `error` | `{"reason": string}` | `{"type":"error","data":{"reason":"invalid code"}}` | Example reasons: `authentication failed`, `invalid JSON`, `already in match`, `unknown game_mode`, `already in queue`, `not in match`, `invalid chars`, `invalid code`, `match not running`, `too many submissions`, `unhandled: <type>` and `match creation failed: <API detail>`. |

For `submit_result`, the engine does not send the raw response text of the
sandbox. It uses a generic message for each verdict so that details of the hidden
tests are not exposed.

Full example of `match_found` with the problem seen in test output:

```json
{
  "type": "match_found",
  "data": {
    "match_id": 12,
    "game_mode": "speed_duel",
    "duration_seconds": 20,
    "opponent": {
      "username": "Louu_Mutumbi",
      "elo": 1000
    },
    "problem": {
      "id": 1,
      "slug": "two-sum",
      "title": "Two Sum",
      "description": "Given a list of integers `nums` and an integer `target`, return the indices of the two numbers that add up to `target`.\n\nExactly one valid pair exists, and you may not use the same element twice. Return the two indices in increasing order.\n\nExample: nums = [2, 7, 11, 15], target = 9  ->  [0, 1]",
      "difficulty": "Easy",
      "game_mode": "speed_duel",
      "function_name": "two_sum",
      "starter_code": "def two_sum(nums, target):\n    # Write your solution here\n    pass\n",
      "time_limit_ms": 2000,
      "memory_limit_mb": 128,
      "visible_tests": [
        {
          "input": [[2, 7, 11, 15], 9],
          "expected": [0, 1]
        },
        {
          "input": [[3, 2, 4], 6],
          "expected": [1, 2]
        }
      ]
    }
  }
}
```

The other examples in the table are messages received or accepted by the engine;
the problem values above are an observed example, not a guarantee that the API
will always return the same problem.

## End reasons and winner

The reasons sent by the current code are:

| `reason` | Meaning | `winner` |
|---|---|---|
| `timeout` | The timer reached zero. | Absent in standard modes and if no player was accepted in optimization mode; in optimization, the only player with an accepted solution wins. |
| `opponent_disconnected` | A player did not reconnect before the end of the grace period (`grace_period_seconds`, 10 seconds by default). The match timer keeps running during the interruption. | The opponent of the disconnected player. |
| `forfeit` | A player gave up during the countdown or the match. | The other player. |
| `solved` | A submission was accepted before any other end of the match; in optimization mode, both players submitted an accepted solution. | Standard modes: first accepted player. Optimization: lowest runtime, then lowest memory, then first accepted solution in a perfect tie. |
| `error` | The room task raised an exception. | Absent. |

The client must therefore not assume that `winner` is always present.

## Duel flow

1. **Connection**: get `access_token`, then open the WebSocket. Wait for
   `connected`; on an authentication error, handle `error` and the `4401`
   closure.
2. **Search**: send `find_match` with an accepted mode. Wait for `queued`. If an
   error arrives, show its `reason` and do not assume a match exists.
3. **Pairing**: wait for `match_found`. Keep `match_id`, `problem`, `game_mode`
   and `duration_seconds` for the duel interface.
4. **Countdown**: show the `countdown` messages (3, 2, 1).
5. **Match start**: on `match_start`, start the interface and the local timer if
   needed. The server `tick` messages are authoritative for the time left.
6. **Progress**: during the match, the client can send `code_pulse` with the
   current number of characters. The opponent only receives `opponent_progress`,
   never the code.
7. **Submission**: send `submit` with the full code. The request is processed in
   an asynchronous task; keep reading the WebSocket. The submitter receives
   `submit_result`. In standard modes, the first `accepted` verdict ends the
   match with `reason: "solved"`. In `optimization` mode, the client must wait
   for two accepted solutions or the end of the timer; the comparison is given in
   `match_end.optimization_results`.
8. **Other possible endings**: `forfeit`, opponent disconnection, timeout or a
   room error can also produce `match_end`.
9. **End**: on `match_end`, stop the match interface and send no more progress or
   submissions for this room.

## Rules and limits

- The server never relays a player's code to the opponent; `code_pulse` only
  contains `chars`.
- Hidden tests and their details are not sent to clients. The `problem` object
  comes from the problems API, described in the client code as containing only
  the visible tests.
- `code_pulse`: at most one relay per player every `0.5` seconds. Faster pulses
  are silently ignored.
- `submit`: at most one submission in progress per player and a new submission at
  most every `2` seconds. An attempt that is too fast produces `error` with
  `reason: "too many submissions"`.
- `submit` accepts at most `50000` characters and rejects empty or
  whitespace-only text.
- Accepted values for `code_pulse.chars` range from `0` to `100000` inclusive.
- The countdown lasts `3` seconds. The default match duration is
  `MATCH_DURATION_SECONDS=20`; a value set in the environment can replace it.
- Currently accepted modes: `speed_duel`, `bug_hunt`, `optimization`.
- In `optimization` mode, an accepted solution is stored with the `runtime_ms`
  and `memory_kb` given by the sandbox. A better accepted submission replaces the
  previous one for that player. The match ends as soon as both players have an
  accepted solution, or when the timer expires. The lowest runtime wins, then the
  lowest memory; in a perfect tie, the first accepted solution wins. On expiry, a
  single player with an accepted solution wins with `reason: "timeout"`; if
  neither has one, there is no `winner`.
- Matchmaking only pairs players in the same mode. The Elo window starts at 100
  points, grows by 25 points per second of waiting and is capped at 800 points.

## Running and testing locally

The commands below are run from `realtime/`, in separate terminals. The backend
API on port `8000` must be started separately.

1. Start the local fake sandbox on port `8001`:

   ```powershell
   python -m uvicorn fake_sandbox:app --host 127.0.0.1 --port 8001
   ```

   This fake service checks `X-Internal-Key` and does not run the submitted code.
2. Start the engine on port `8002`:

   ```powershell
   python -m uvicorn main:app --host 127.0.0.1 --port 8002
   ```

3. Open `test_client.html` in a browser, paste a token obtained from the API,
   then connect the WebSocket. The buttons let you search for a match, simulate
   progress, submit code, forfeit or disconnect.
4. For the automated tests, provide the passwords through the environment,
   without saving them in this file:

   ```powershell
   $env:REALTIME_TEST_JEREMIE_PASSWORD = "<test-password>"
   $env:REALTIME_TEST_LOUU_PASSWORD = "<test-password>"
   python test_disconnect.py
   python test_forfeit.py
   python test_pulse.py
   python test_submit.py
   python test_optimization.py
   ```

   `test_submit.py` and `test_optimization.py` need the fake sandbox running on
   port `8001`. All tests need the engine and the API running on their usual
   ports. The optimization test waits for the real match duration in its scenario
   with a single accepted solution.
