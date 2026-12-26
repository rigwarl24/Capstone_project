import asyncio
import logging
import time
from dataclasses import dataclass, field

log = logging.getLogger("coderace.matchmaking")

BASE_WINDOW = 100      # allowed Elo difference at the start
WINDOW_GROWTH = 25     # +25 Elo for every second of waiting
MAX_WINDOW = 800
TICK_SECONDS = 1.0


@dataclass
class QueueEntry:
    username: str
    elo: int
    game_mode: str
    joined_at: float = field(default_factory=time.monotonic)

    def window(self, now: float) -> float:
        return min(MAX_WINDOW, BASE_WINDOW + WINDOW_GROWTH * (now - self.joined_at))


class Matchmaker:
    def __init__(self, on_pair):
        self.queue: dict[str, QueueEntry] = {}
        self.on_pair = on_pair            # async function(a, b) called for every pair
        self._lock = asyncio.Lock()
        self._task: asyncio.Task | None = None

    def start(self):
        self._task = asyncio.create_task(self._loop())

    async def stop(self):
        if self._task:
            self._task.cancel()

    async def add(self, entry: QueueEntry) -> bool:
        async with self._lock:
            if entry.username in self.queue:
                return False
            self.queue[entry.username] = entry
            return True

    async def remove(self, username: str) -> bool:
        async with self._lock:
            return self.queue.pop(username, None) is not None

    def _find_pairs(self, now: float) -> list[tuple[QueueEntry, QueueEntry]]:
        pairs, used = [], set()
        waiting = sorted(self.queue.values(), key=lambda e: e.joined_at)
        for a in waiting:                  # the player who waited longest goes first
            if a.username in used:
                continue
            best, best_diff = None, None
            for b in waiting:
                if b.username == a.username or b.username in used:
                    continue
                if b.game_mode != a.game_mode:
                    continue
                diff = abs(a.elo - b.elo)
                if diff <= max(a.window(now), b.window(now)) and (
                    best is None or diff < best_diff
                ):
                    best, best_diff = b, diff
            if best is not None:
                used.update({a.username, best.username})
                pairs.append((a, best))
        return pairs

    async def _loop(self):
        while True:
            await asyncio.sleep(TICK_SECONDS)
            try:
                async with self._lock:
                    pairs = self._find_pairs(time.monotonic())
                    for a, b in pairs:
                        del self.queue[a.username]
                        del self.queue[b.username]
                for a, b in pairs:
                    asyncio.create_task(self._safe_pair(a, b))
            except Exception:
                log.exception("matchmaking loop error")

    async def _safe_pair(self, a: QueueEntry, b: QueueEntry):
        try:
            await self.on_pair(a, b)
        except Exception:
            log.exception("pairing failed")