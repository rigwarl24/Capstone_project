C_FIND_MATCH= "find_match"
C_CANCEL_QUEUE= "cancel_queue"
C_CODE_PULSE= "code_pulse"
C_TEST_RESULT= "test_result"
C_SUBMIT= "submit"
C_FORFIT= "forfeit"

# Messages envoyes par le SERVER vers le client
S_CONNECTED= "connected"
S_QUEUED= "queued"
S_QUEUE_CANCELLED = "queue_cancelled"
S_MATCH_FOUND= "match_found"
S_COUNTDOWN= "countdown"
S_OPPONENT_PROGRESS= "opponent_progress"
S_MATCH_END= "match_end"
S_ERROR= "error"

def make_msg(msg_type: str, data: dict | None = None) -> dict:
    return {"type": msg_type, "data": data or {}}