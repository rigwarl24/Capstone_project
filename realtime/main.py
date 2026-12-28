import asyncio
import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

import api_client as api
from config import settings
from manager import Player, manager
from matchmaking import Matchmaker, QueueEntry
from protocol import (
    C_CANCEL_QUEUE, C_CODE_PULSE, C_FIND_MATCH, C_FORFEIT, C_RUN_TESTS, C_SUBMIT,
    S_CONNECTED,
    S_ERROR, S_MATCH_FOUND, S_QUEUE_CANCELLED, S_QUEUED, make_msg,
)
from room import registry

log = logging.getLogger("coderace.main")
GAME_MODES = {"speed_duel", "bug_hunt", "optimization"}


_old_matches_closed = False
_closing_old_matches = asyncio.Lock()


async def close_old_matches():
    """Matches from before a restart have no room any more and would block their players.

    Runs once, before the first new match. The API may start later than the engine, so a
    failed call is repeated when the first two players are paired.
    """
    global _old_matches_closed
    async with _closing_old_matches:
        if not _old_matches_closed:
            result = await api.abandon_open_matches()
            _old_matches_closed = True
            if result["abandoned"]:
                log.warning("closed %s unfinished match(es) from before the restart",
                            result["abandoned"])


async def start_match(a: QueueEntry, b: QueueEntry):
    """Called when two players have been paired."""
    # A player may have left in the meantime: put the other one back in the queue
    for me, other in ((a, b), (b, a)):
        if not manager.is_online(me.username):
            if manager.is_online(other.username):
                await matchmaker.add(other)
            return

    try:
        await close_old_matches()
        match = await api.create_match(a.username, b.username, a.game_mode)
        problem = await api.get_problem(match["problem_id"])
    except api.ApiError as error:
        for entry in (a, b):
            await manager.send(entry.username, make_msg(
                S_ERROR, {"reason": f"match creation failed: {error.detail}"}))
        return

    for me, opponent in ((a, b), (b, a)):
        await manager.send(me.username, make_msg(S_MATCH_FOUND, {
            "match_id": match["id"],
            "game_mode": match["game_mode"],
            "duration_seconds": settings.match_duration_seconds,
            "opponent": {"username": opponent.username, "elo": opponent.elo},
            "problem": problem,
        }))

    # The duel room: countdown, then the match timer
    room = registry.create(
        match["id"], match["problem_id"], match["game_mode"],
        [a.username, b.username],
        settings.match_duration_seconds,
        problem=problem, elos={a.username: a.elo, b.username: b.elo})
    room.start()


matchmaker = Matchmaker(on_pair=start_match)


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        await close_old_matches()
    except api.ApiError:
        pass  # the API is not ready yet
    matchmaker.start()
    yield
    await matchmaker.stop()
    await api.close()


app = FastAPI(title="CodeRace Realtime Engine", lifespan=lifespan)


@app.get("/health")
async def health():
    return {"status": "ok", "online": len(manager.active),
            "queued": len(matchmaker.queue), "rooms": len(registry.by_match)}


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket, token: str = ""):
    # A browser cannot set headers on a WebSocket, so the JWT is a URL parameter
    await ws.accept()
    try:
        profile = await api.get_me(token)
    except api.ApiError:
        await ws.send_json(make_msg(S_ERROR, {"reason": "authentication failed"}))
        await ws.close(code=4401)
        return

    player = Player(user_id=profile["id"], username=profile["username"],
                    elo=profile["elo_rating"], ws=ws)
    await manager.register(player)
    await matchmaker.remove(player.username)  # drop a search started in an older tab
    room = registry.get_by_player(player.username)
    await manager.send(player.username, make_msg(S_CONNECTED, {
        "username": player.username, "elo": player.elo,
        "rank_tier": profile["rank_tier"],
        "in_match": room is not None and not room.ended}))
    if room:
        await room.connection_restored(player.username, ws)

    try:
        while True:
            try:
                message = await ws.receive_json()
            except (json.JSONDecodeError, ValueError):
                await manager.send(player.username, make_msg(S_ERROR, {"reason": "invalid JSON"}))
                continue
            if not isinstance(message, dict):
                continue

            msg_type, data = message.get("type"), message.get("data") or {}

            if msg_type == C_FIND_MATCH:
                if registry.get_by_player(player.username):
                    await manager.send(player.username, make_msg(S_ERROR, {"reason": "already in match"}))
                    continue
                mode = data.get("game_mode", "speed_duel")
                if mode not in GAME_MODES:
                    await manager.send(player.username, make_msg(S_ERROR, {"reason": "unknown game_mode"}))
                    continue
                added = await matchmaker.add(QueueEntry(player.username, player.elo, mode))
                if added:
                    await manager.send(player.username, make_msg(
                        S_QUEUED, {"game_mode": mode, "queue_size": len(matchmaker.queue)}))
                else:
                    await manager.send(player.username, make_msg(S_ERROR, {"reason": "already in queue"}))

            elif msg_type == C_CANCEL_QUEUE:
                await matchmaker.remove(player.username)
                await manager.send(player.username, make_msg(S_QUEUE_CANCELLED))

            elif msg_type == C_FORFEIT:
                room = registry.get_by_player(player.username)
                if room is None:
                    await manager.send(
                        player.username, make_msg(S_ERROR, {"reason": "not in match"}))
                else:
                    await room.forfeit(player.username)

            elif msg_type == C_CODE_PULSE:
                room = registry.get_by_player(player.username)
                if room is None:
                    continue
                chars = data.get("chars") if isinstance(data, dict) else None
                if (
                    not isinstance(chars, int)
                    or isinstance(chars, bool)
                    or not 0 <= chars <= 100000
                ):
                    await manager.send(
                        player.username, make_msg(S_ERROR, {"reason": "invalid chars"}))
                else:
                    await room.relay_progress(player.username, chars)

            elif msg_type in (C_SUBMIT, C_RUN_TESTS):
                room = registry.get_by_player(player.username)
                if room is None:
                    await manager.send(
                        player.username, make_msg(S_ERROR, {"reason": "not in match"}))
                    continue
                code = data.get("code") if isinstance(data, dict) else None
                if not isinstance(code, str) or not code.strip() or len(code) > 50000:
                    await manager.send(
                        player.username, make_msg(S_ERROR, {"reason": "invalid code"}))
                    continue
                action = room.submit if msg_type == C_SUBMIT else room.run_tests
                asyncio.create_task(action(player.username, code))

            else:
                await manager.send(player.username, make_msg(S_ERROR, {"reason": f"unhandled: {msg_type}"}))

    except WebSocketDisconnect:
        pass
    finally:
        if manager.disconnect(player):
            await matchmaker.remove(player.username)
            room = registry.get_by_player(player.username)
            log.warning(
                "%s disconnected at %s, room: %s, match_id: %s",
                player.username,
                datetime.now().strftime("%H:%M:%S"),
                room,
                room.match_id if room else "none",
            )
            if room:
                await room.connection_lost(player.username)