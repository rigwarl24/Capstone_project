# CodeRace – Frontend (Member 1)

Pages: `index`, `login`, `register`, `profile`, `leaderboard`, `arena`.
Stack: HTML5 + Tailwind (CDN) + JavaScript + Monaco Editor.

## Run locally

Start the API (port 8000), the sandbox (port 8001) and the real-time engine
(port 8002) first, then:

```bash
cd frontend
python -m http.server 5500
# open http://localhost:5500
```

To play a match on one computer, log in with two accounts in two different
browsers (or one normal and one private window) and choose the same game mode.

## Files

- `js/common.js`: menu, theme, session, game mode choice and REST API calls.
  All data comes from the API; there is no demo data.
- `js/arena.js`: the arena page (editor, test list, console, result window).
- `js/realtime.js`: the WebSocket connection to the real-time engine. The
  messages are described in `realtime/PROTOCOL.md`.

The site calls the API and the engine on the same host name that is in the
address bar, on ports 8000 and 8002.
