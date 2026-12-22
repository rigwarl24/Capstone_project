# Messages envoyés par le CLIENT vers le serveur
C_FIND_MATCH = "find_match"
C_CANCEL_QUEUE = "cancel_queue"
C_CODE_PULSE = "code_pulse"
C_TEST_RESULT = "test_result"
C_SUBMIT = "submit"
C_FORFEIT = "forfeit"

# Messages envoyés par le SERVEUR vers le client
S_CONNECTED = "connected"
S_QUEUED = "queued"
S_QUEUE_CANCELLED = "queue_cancelled"
S_MATCH_FOUND = "match_found"
S_COUNTDOWN = "countdown"
S_MATCH_START = "match_start"
S_TICK = "tick"
S_OPPONENT_PROGRESS = "opponent_progress"
S_OPPONENT_RESULT = "opponent_result"
S_OPPONENT_CONNECTION_LOST = "opponent_connection_lost"
S_OPPONENT_RECONNECTED = "opponent_reconnected"
S_RECONNECTED = "reconnected"
S_MATCH_END = "match_end"
S_ERROR = "error"
S_SUBMIT_RESULT = "submit_result"


def make_msg(msg_type: str, data: dict | None = None) -> dict:
    return {"type": msg_type, "data": data or {}}