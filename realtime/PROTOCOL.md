# Real-time engine protocol

This document describes what is currently implemented in `realtime/`.
Every message is a JSON object with `type` and `data`:

```json
{"type": "...", "data": {}}
```

## Connection

1. Get a token from the API (port `8000`):

   ```http
   POST http://127.0.0.1:8000/api/auth/login
   Content-Type: application/x-www-form-urlencoded

   username=<username>&password=<password>
   ```

2. Open the WebSocket with the `access_token` from the response:

   ```text
   ws://127.0.0.1:8002/ws?token=<access_token>
   ```

   A browser cannot set headers on a WebSocket, so the token is in the URL. The
   engine checks it with the API.

Close codes used by the engine:

| Code | Meaning |
|---|---|
| `4401` | The token is wrong or expired. `error` with `authentication failed` is sent first. |
| `4409` | The same player opened a new connection (another tab), which replaced this one. |

## Messages from the client

| `type` | `data` | Answer or error |
|---|---|---|
| `find_match` | `{"game_mode": string}`: `speed_duel` (default), `bug_hunt` or `optimization` | `queued`, then `match_found`. Errors: `already in match`, `unknown game_mode`, `already in queue`. |
| `cancel_queue` | `{}` | `queue_cancelled`, even if the player was not in the queue. |
| `code_pulse` | `{"chars": int}` from 0 to 100000 | Relayed to the opponent as `opponent_progress`, at most once every 0.5 s; faster ones are ignored. Ignored without a match. Error: `invalid chars`. |
| `run_tests` | `{"code": string}` | Private `run_result`. Runs the visible tests only and never ends the match. Same errors as `submit`. |
| `submit` | `{"code": string}`, 1 to 50000 characters, not only spaces | Private `submit_result` for all tests. Errors: `not in match`, `invalid code`, `match not running`, `too many submissions`. |
| `forfeit` | `{}` | `match_end` with `reason: "forfeit"`; the opponent wins. Also works during the countdown. Error: `not in match`. |

`run_tests` and `submit` share one limit: one run at a time and at least 2
seconds between two runs.

A malformed JSON gives `error` with `invalid JSON`; an unknown type gives
`unhandled: <type>`; JSON that is not an object is ignored.

## Messages from the server

| `type` | `data` | When |
|---|---|---|
| `connected` | `{"username", "elo", "rank_tier", "in_match": bool}` | After the token is accepted. If `in_match` is true, `reconnected` follows. |
| `queued` | `{"game_mode", "queue_size"}` | The player joined the queue. |
| `queue_cancelled` | `{}` | After `cancel_queue`. |
| `match_found` | `{"match_id", "game_mode", "duration_seconds", "opponent": {"username", "elo"}, "problem"}` | Sent to both paired players. |
| `countdown` | `{"match_id", "seconds"}` | Every second before the start: 3, 2, 1. |
| `match_start` | `{"match_id", "duration_seconds"}` | The match timer starts. |
| `tick` | `{"match_id", "remaining"}` | About once per second; `remaining` is rounded up. |
| `opponent_progress` | `{"match_id", "chars"}` | The opponent is typing. The code itself is never sent. |
| `run_result` | see below | Private answer to `run_tests`. |
| `submit_result` | see below | Private answer to `submit`. |
| `opponent_result` | `{"match_id", "passed", "total"}` | The opponent submitted a solution. |
| `opponent_connection_lost` | `{"match_id", "seconds"}` | The opponent disconnected and has `seconds` to come back. |
| `opponent_reconnected` | `{"match_id"}` | The opponent came back in time. |
| `reconnected` | `{"match_id", "game_mode", "started": bool, "remaining", "opponent": {"username", "elo"}, "problem"}` | Sent to the player who came back, with everything needed to draw the arena again. |
| `match_end` | `{"match_id", "reason", "winner"?, "optimization_results"?}` | The match is over. |
| `rating_update` | `{"match_id", "elo_before", "elo_change", "elo"}` | After `match_end`, once the API has saved the result. Not sent if the match has no rating change or could not be saved. |
| `error` | `{"reason"}` | See the client messages; also `match creation failed: <API detail>`. |

### `problem`

The answer of `GET /api/problems/{id}`: `id`, `slug`, `title`, `description`,
`difficulty`, `game_mode`, `function_name`, `starter_code`, `time_limit_ms`,
`memory_limit_mb`, `visible_tests` and `total_tests` (visible and hidden). The
hidden tests themselves are never sent.

### `run_result` and `submit_result`

```json
{
  "type": "run_result",
  "data": {
    "match_id": 12,
    "verdict": "wrong_answer",
    "passed": 1,
    "total": 2,
    "message": "Wrong answer",
    "error": null,
    "results": [
      {"hidden": false, "status": "accepted", "input": [[3, 2, 4], 6], "expected": [1, 2], "output": [1, 2]},
      {"hidden": false, "status": "wrong_answer", "input": [[2, 7, 11, 15], 9], "expected": [0, 1], "output": null}
    ]
  }
}
```

- `verdict`: `accepted`, `wrong_answer`, `compile_error`, `runtime_error`,
  `time_limit_exceeded`, `memory_limit_exceeded`, `output_limit_exceeded` or
  `internal_error`.
- `error`: details if the code could not be loaded (for example, a syntax error),
  otherwise `null`.
- `results`: one entry per test, in order. `status` is a verdict, or `not_run` if
  the test was not reached. A hidden test has only `hidden` and `status`.
- If the sandbox does not answer, the verdict is `internal_error` with 0 / 0.

## End of a match

| `reason` | Meaning | `winner` |
|---|---|---|
| `solved` | Speed Duel, Bug Hunt: a solution passed all tests. Optimization: both players have an accepted solution. | First accepted player. In Optimization: lower runtime, then lower memory, then the first accepted. |
| `timeout` | The time is over. | None (draw). In Optimization, the only player with an accepted solution wins. |
| `forfeit` | A player gave up. | The other player. |
| `opponent_disconnected` | A player did not come back within the grace period (10 s by default). The match timer does not stop during this time. | The other player. |
| `error` | Internal error in the room. | None. |

`winner` can therefore be missing. In Optimization, `optimization_results` gives
`{"<username>": {"runtime_ms", "memory_kb"}}` for both players, with `null`
values for a player without an accepted solution. Each player's best accepted
submission is kept.

## Settings

- Match duration: `MATCH_DURATION_SECONDS` in `.env`, 300 (5 minutes) by default.
- Matchmaking: same mode only. The Elo window starts at 100, grows by 25 per
  second of waiting and stops at 800.

## Run and test locally

From `realtime/`, with the API already running on port `8000`:

```powershell
python -m uvicorn main:app --host 127.0.0.1 --port 8002
```

`test_client.html` is a simple page for sending messages by hand.

Automated tests need the API and the engine. They use two accounts whose
passwords are given in the environment (never save them in a file of the
repository):

```powershell
$env:REALTIME_TEST_JEREMIE_PASSWORD = "<test-password>"
$env:REALTIME_TEST_LOUU_PASSWORD = "<test-password>"
python test_disconnect.py
python test_forfeit.py
python test_pulse.py
python test_reconnect.py
python test_submit.py
python test_tle.py
```

`test_submit.py` and `test_tle.py` need the real sandbox on port `8001`.
`test_optimization.py` needs the fake one instead, because it chooses the
runtime and memory values itself:

```powershell
python -m uvicorn fake_sandbox:app --host 127.0.0.1 --port 8001
```

`test_reconnect.py` and `test_optimization.py` wait until the match time is
over. To make them faster, start the engine with
`$env:MATCH_DURATION_SECONDS = "20"`.
