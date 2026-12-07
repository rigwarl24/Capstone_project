import asyncio
import logging
import math
import time

from manager import manager
import api_client
from protocol import (
    S_COUNTDOWN, S_MATCH_END, S_MATCH_START, S_OPPONENT_PROGRESS, S_TICK, make_msg,
)

log = logging.getLogger("coderace.room")

COUNTDOWN_SECONDS = 3


class Room:
    """Un duel entre deux joueurs : compte à rebours, puis chronomètre."""

    def __init__(self, match_id: int, players: list[str], duration_seconds: int, registry):
        self.match_id = match_id
        self.players = players
        self.duration = duration_seconds
        self.registry = registry
        self.started_at: float | None = None
        self.ended = False
        self._task: asyncio.Task | None = None
        self._last_progress_at: dict[str, float] = {}

    def start(self):
        self._task = asyncio.create_task(self._run())

    async def broadcast(self, msg_type: str, data: dict | None = None):
        for username in self.players:
            await manager.send(username, make_msg(msg_type, data))

    def remaining(self) -> float:
        if self.started_at is None:
            return float(self.duration)
        return self.duration - (time.monotonic() - self.started_at)

    async def _run(self):
        try:
            for seconds in range(COUNTDOWN_SECONDS, 0, -1):
                await self.broadcast(S_COUNTDOWN, {"match_id": self.match_id, "seconds": seconds})
                await asyncio.sleep(1)

            self.started_at = time.monotonic()
            await self.broadcast(S_MATCH_START, {
                "match_id": self.match_id, "duration_seconds": self.duration})

            while self.remaining() > 0:
                await self.broadcast(S_TICK, {
                    "match_id": self.match_id, "remaining": math.ceil(self.remaining())})
                await asyncio.sleep(1)

            await self.end("timeout")
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("room crashed")
            await self.end("error")

    async def end(self, reason: str, **extra):
        """Termine le duel (une seule fois) et prévient les deux joueurs."""
        if self.ended:
            return
        self.ended = True
        if self._task and self._task is not asyncio.current_task():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        await self.broadcast(S_MATCH_END, {"match_id": self.match_id, "reason": reason, **extra})
        winner = extra.get("winner")
        try:
            await api_client.finish_match(
                self.match_id,
                winner_username=winner,
                abandoned=(reason != "timeout" and winner is None),
            )
        except api_client.ApiError as error:
            log.error("finish_match failed for match %s: %s", self.match_id, error)
        finally:
            self.registry.remove(self)

    async def forfeit(self, username: str):
        if self.ended or self.started_at is None or username not in self.players:
            return
        winner = next(player for player in self.players if player != username)
        await self.end("forfeit", winner=winner)

    async def relay_progress(self, username: str, chars: int):
        if self.ended or self.started_at is None or username not in self.players:
            return

        now = time.monotonic()
        last_sent = self._last_progress_at.get(username)
        if last_sent is not None and now - last_sent < 0.5:
            return

        opponent = next(player for player in self.players if player != username)
        self._last_progress_at[username] = now
        await manager.send(opponent, make_msg(
            S_OPPONENT_PROGRESS, {"match_id": self.match_id, "chars": chars}))


class RoomRegistry:
    """Le carnet des salles ouvertes : retrouver la salle d'un joueur."""

    def __init__(self):
        self.by_match: dict[int, Room] = {}
        self.by_player: dict[str, Room] = {}

    def create(self, match_id: int, players: list[str], duration_seconds: int) -> Room:
        room = Room(match_id, players, duration_seconds, self)
        self.by_match[match_id] = room
        for username in players:
            self.by_player[username] = room
        return room

    def get_by_player(self, username: str) -> Room | None:
        return self.by_player.get(username)

    def remove(self, room: Room):
        self.by_match.pop(room.match_id, None)
        for username in room.players:
            if self.by_player.get(username) is room:
                del self.by_player[username]


registry = RoomRegistry()