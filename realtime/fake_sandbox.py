"""Faux sandbox réservé aux tests locaux; n'exécute jamais le code soumis."""

import hmac
from typing import Literal

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from config import settings


app = FastAPI(title="CodeRace Fake Sandbox")


class ExecuteRequest(BaseModel):
    problem_id: int
    code: str
    scope: Literal["visible", "all"]


@app.get("/api/health")
async def health():
    return {"status": "ok"}


@app.post("/api/execute")
async def execute(
    request: ExecuteRequest,
    internal_key: str | None = Header(default=None, alias="X-Internal-Key"),
):
    if internal_key is None or not hmac.compare_digest(
        internal_key, settings.internal_api_key
    ):
        raise HTTPException(status_code=403, detail="Invalid internal key")

    if "return [0, 1]" in request.code:
        return {
            "verdict": "accepted",
            "passed": 2,
            "total": 2,
            "message": "All tests passed",
        }
    if "SYNTAXERR" in request.code:
        return {
            "verdict": "compile_error",
            "passed": 0,
            "total": 2,
            "message": "Compilation failed",
        }
    return {
        "verdict": "wrong_answer",
        "passed": 0,
        "total": 2,
        "message": "Some tests failed",
    }
