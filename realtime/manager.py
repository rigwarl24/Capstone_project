from dataclasses import dataclass

from fastapi import WebSocket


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
        if old is not None:               # même joueur, nouvel onglet
            try:
                await old.ws.close()
            except RuntimeError:
                pass

    def disconnect(self, player: Player) -> bool:
        """True si c'était bien la connexion courante du joueur."""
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
            pass  # connexion déjà morte : le handler de déconnexion s'en occupe


manager = ConnectionManager()