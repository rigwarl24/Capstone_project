# Capstone_project

CodeRace: real-time 1v1 coding duels.

## Run everything on Windows

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) and
[Python](https://www.python.org/downloads/) 3.11 or newer.

1. Open Docker Desktop and wait until it is ready.
2. Double-click `start.bat`. The first start takes a few minutes: it installs the
   Python packages, downloads MySQL and creates the `.env` files.
3. The site opens at http://localhost:5500. Keep the black window open while you
   play and press Ctrl+C in it to stop everything.

To play on one computer, log in as two players: one in a normal window and one
in a private window. Accounts and matches are kept between starts.

## Play online

Double-click `start-online.bat` instead of `start.bat`. It starts the same project and
prints a public `https://....trycloudflare.com` link. Nobody else has to install anything.

- No account, domain or router settings are needed. The first start downloads the
  `cloudflare/cloudflared` Docker image.
- The link works only while the window is open and the computer is on, and it is
  different after every start. Keep the laptop plugged in and do not close the lid.
- Players' code runs in closed Docker containers on this computer. Give the link only to
  people you know and stop the project (Ctrl+C) after the demo.
- This is a demo setup: a Cloudflare Quick Tunnel has no guarantee and allows up to 200
  requests at the same time.

Only `online/gateway.py` is visible from the internet. It serves the site, forwards the
public API calls and the WebSocket, and limits the number of requests and wrong passwords.

## Notes

If `backend/.env` already points to your own MySQL server, it is used instead of
the Docker one. If something does not start, look in the `logs` folder.
