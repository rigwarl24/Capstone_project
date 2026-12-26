from dataclasses import dataclass

from fastapi import WebSocket


CLOSE_REPLACED = 4409  # the player opened the arena in another tab


@dataclass
class Player:
    user_id: int
    username: str
    elo: int
    ws: WebSocket


class ConnectionManager:
    def __init__(self):
        self.active: dict[str, Player] = {}

    async def register(self, player: Player):
        old = self.active.get(player.username)
        self.active[player.username] = player
        if old is not None:               # same player, new tab
            try:
                await old.ws.close(code=CLOSE_REPLACED)
            except RuntimeError:
                pass

    def disconnect(self, player: Player) -> bool:
        """True if this was the current connection of the player."""
        if self.active.get(player.username) is player:
            del self.active[player.username]
            return True
        return False

    def is_online(self, username: str) -> bool:
        return username in self.active

    async def send(self, username: str, message: dict):
        player = self.active.get(username)
        if player is None:
            return
        try:
            await player.ws.send_json(message)
        except Exception:
            pass  # dead connection: the disconnect handler takes care of it


manager = ConnectionManager()