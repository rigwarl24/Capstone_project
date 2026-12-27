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

If `backend/.env` already points to your own MySQL server, it is used instead of
the Docker one. If something does not start, look in the `logs` folder.
