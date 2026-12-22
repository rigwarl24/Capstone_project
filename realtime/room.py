import asyncio
import logging
import math
import time
from numbers import Real

from manager import manager
import api_client
from config import settings
from protocol import (
    S_COUNTDOWN, S_ERROR, S_MATCH_END, S_MATCH_START,
    S_OPPONENT_CONNECTION_LOST, S_OPPONENT_PROGRESS, S_OPPONENT_RECONNECTED, S_OPPONENT_RESULT,
    S_RECONNECTED, S_SUBMIT_RESULT, S_TICK, make_msg,
)

log = logging.getLogger("coderace.room")

COUNTDOWN_SECONDS = 3


class Room:
    """Un duel entre deux joueurs : compte à rebours, puis chronomètre."""

    def __init__(
        self, match_id: int, problem_id: int, game_mode: str, players: list[str],
        duration_seconds: int, registry,
    ):
        self.match_id = match_id
        self.problem_id = problem_id
        self.game_mode = game_mode
        self.players = players
        self.duration = duration_seconds
        self.registry = registry
        self.started_at: float | None = None
        self.ended = False
        self._task: asyncio.Task | None = None
        self._connection_loss_tasks: dict[str, asyncio.Task] = {}
        self._last_progress_at: dict[str, float] = {}
        self._last_submission_at: dict[str, float] = {}
        self._submissions_in_progress: set[str] = set()
        self._optimization_results: dict[str, dict] = {}
        self._accepted_submission_order = 0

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

            if self.game_mode == "optimization":
                winner = self._optimization_winner()
                extra = {"optimization_results": self._optimization_results_payload()}
                if winner is not None:
                    extra["winner"] = winner
                await self.end("timeout", **extra)
            else:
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
        if self.game_mode == "optimization":
            extra.setdefault("optimization_results", self._optimization_results_payload())
        await self._finish(reason, extra)

    async def _finish(self, reason: str, extra: dict):
        current_task = asyncio.current_task()
        connection_loss_tasks = list(self._connection_loss_tasks.values())
        self._connection_loss_tasks.clear()
        for task in connection_loss_tasks:
            if task is not current_task:
                task.cancel()
        pending_tasks = [
            task for task in connection_loss_tasks if task is not current_task
        ]
        if pending_tasks:
            await asyncio.gather(*pending_tasks, return_exceptions=True)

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
                abandoned=(
                    reason == "forfeit"
                    or (reason != "timeout" and winner is None)
                ),
            )
        except api_client.ApiError as error:
            log.error("finish_match failed for match %s: %s", self.match_id, error)
        finally:
            self.registry.remove(self)

    async def connection_lost(self, username: str):
        if (
            self.ended
            or username not in self.players
            or manager.is_online(username)
        ):
            return

        previous_task = self._connection_loss_tasks.pop(username, None)
        if previous_task is not None:
            previous_task.cancel()

        self._connection_loss_tasks[username] = asyncio.create_task(
            self._expire_connection_grace(username))
        opponent = next(player for player in self.players if player != username)
        await manager.send(opponent, make_msg(
            S_OPPONENT_CONNECTION_LOST, {
                "match_id": self.match_id,
                "seconds": settings.grace_period_seconds,
            }))

    async def _expire_connection_grace(self, username: str):
        task = asyncio.current_task()
        try:
            await asyncio.sleep(settings.grace_period_seconds)
            if (
                self.ended
                or manager.is_online(username)
                or self._connection_loss_tasks.get(username) is not task
            ):
                return

            winner = next(player for player in self.players if player != username)
            await self.end("opponent_disconnected", winner=winner)
        finally:
            if self._connection_loss_tasks.get(username) is task:
                del self._connection_loss_tasks[username]

    async def connection_restored(self, username: str, websocket):
        if (
            self.ended
            or username not in self.players
            or manager.active.get(username) is None
            or manager.active[username].ws is not websocket
        ):
            return

        task = self._connection_loss_tasks.pop(username, None)
        if task is not None:
            task.cancel()

        await manager.send(username, make_msg(S_RECONNECTED, {
            "match_id": self.match_id,
            "remaining": max(0, math.ceil(self.remaining())),
        }))
        opponent = next(player for player in self.players if player != username)
        await manager.send(opponent, make_msg(
            S_OPPONENT_RECONNECTED, {"match_id": self.match_id}))

    async def forfeit(self, username: str):
        if self.ended or username not in self.players:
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

    def _optimization_results_payload(self) -> dict:
        results = {}
        for username in self.players:
            result = self._optimization_results.get(username)
            results[username] = {
                "runtime_ms": result["runtime_ms"] if result else None,
                "memory_kb": result["memory_kb"] if result else None,
            }
        return results

    def _optimization_winner(self) -> str | None:
        if not self._optimization_results:
            return None
        return min(
            self._optimization_results,
            key=lambda username: (
                self._optimization_results[username]["runtime_ms"],
                self._optimization_results[username]["memory_kb"],
                self._optimization_results[username]["accepted_order"],
            ),
        )

    def _record_optimization_result(self, username: str, result: dict) -> bool:
        runtime_ms = result.get("runtime_ms")
        memory_kb = result.get("memory_kb")
        if not all(
            isinstance(value, Real)
            and not isinstance(value, bool)
            and math.isfinite(value)
            and value >= 0
            for value in (runtime_ms, memory_kb)
        ):
            return False

        previous = self._optimization_results.get(username)
        if previous is None:
            self._accepted_submission_order += 1
            accepted_order = self._accepted_submission_order
        else:
            accepted_order = previous["accepted_order"]
            if (runtime_ms, memory_kb) >= (
                previous["runtime_ms"], previous["memory_kb"],
            ):
                return True

        self._optimization_results[username] = {
            "runtime_ms": runtime_ms,
            "memory_kb": memory_kb,
            "accepted_order": accepted_order,
        }
        return True

    async def submit(self, username: str, code: str):
        if self.ended or self.started_at is None:
            await manager.send(
                username, make_msg(S_ERROR, {"reason": "match not running"}))
            return

        now = time.monotonic()
        last_submission = self._last_submission_at.get(username)
        if (
            username in self._submissions_in_progress
            or (last_submission is not None and now - last_submission < 2)
        ):
            await manager.send(
                username, make_msg(S_ERROR, {"reason": "too many submissions"}))
            return

        self._last_submission_at[username] = now
        self._submissions_in_progress.add(username)
        try:
            try:
                result = await api_client.execute_code(
                    self.problem_id, code, scope="all")
            except api_client.ApiError:
                await manager.send(username, make_msg(S_SUBMIT_RESULT, {
                    "match_id": self.match_id,
                    "verdict": "internal_error",
                    "passed": 0,
                    "total": 0,
                    "message": "judge unavailable",
                }))
                return

            verdict = result.get("verdict", "internal_error")
            if verdict not in {
                "accepted", "wrong_answer", "compile_error", "runtime_error",
                "time_limit_exceeded", "memory_limit_exceeded",
                "output_limit_exceeded", "internal_error",
            }:
                verdict = "internal_error"
            if (
                self.game_mode == "optimization"
                and verdict == "accepted"
                and not self.ended
                and not self._record_optimization_result(username, result)
            ):
                verdict = "internal_error"

            if self.game_mode == "optimization":
                solves_match = (
                    verdict == "accepted"
                    and not self.ended
                    and len(self._optimization_results) == len(self.players)
                )
                winner = self._optimization_winner() if solves_match else None
            else:
                solves_match = verdict == "accepted" and not self.ended
                winner = username if solves_match else None

            if solves_match:
                self.ended = True
                if self._task and self._task is not asyncio.current_task():
                    self._task.cancel()
            messages = {
                "accepted": "Accepted",
                "wrong_answer": "Wrong answer",
                "compile_error": "Compilation error",
                "runtime_error": "Runtime error",
                "time_limit_exceeded": "Time limit exceeded",
                "memory_limit_exceeded": "Memory limit exceeded",
                "output_limit_exceeded": "Output limit exceeded",
                "internal_error": "Judge error",
            }
            passed = result.get("passed", 0)
            total = result.get("total", 0)
            await manager.send(username, make_msg(S_SUBMIT_RESULT, {
                "match_id": self.match_id,
                "verdict": verdict,
                "passed": passed if isinstance(passed, int) and not isinstance(passed, bool) else 0,
                "total": total if isinstance(total, int) and not isinstance(total, bool) else 0,
                "message": messages[verdict],
            }))
            opponent = next(player for player in self.players if player != username)
            await manager.send(opponent, make_msg(S_OPPONENT_RESULT, {
                "match_id": self.match_id,
                "passed": passed if isinstance(passed, int) and not isinstance(passed, bool) else 0,
                "total": total if isinstance(total, int) and not isinstance(total, bool) else 0,
            }))
            if solves_match:
                extra = {"winner": winner}
                if self.game_mode == "optimization":
                    extra["optimization_results"] = self._optimization_results_payload()
                await self._finish("solved", extra)
        finally:
            self._submissions_in_progress.discard(username)


class RoomRegistry:
    """Le carnet des salles ouvertes : retrouver la salle d'un joueur."""

    def __init__(self):
        self.by_match: dict[int, Room] = {}
        self.by_player: dict[str, Room] = {}

    def create(
        self, match_id: int, problem_id: int, game_mode: str, players: list[str],
        duration_seconds: int,
    ) -> Room:
        room = Room(match_id, problem_id, game_mode, players, duration_seconds, self)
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