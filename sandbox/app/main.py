import hmac
import logging
import subprocess
import threading
from typing import Annotated, Literal

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from .config import settings
from .executor import IMAGE, execute

logger = logging.getLogger("uvicorn.error")

app = FastAPI(title="CodeRace Sandbox", version="0.1.0",
              description="Runs player code in isolated Docker containers")

run_slots = threading.BoundedSemaphore(settings.max_concurrent_runs)


def require_internal_key(x_internal_key: Annotated[str | None, Header()] = None) -> None:
    if x_internal_key is None or not hmac.compare_digest(
        x_internal_key.encode(), settings.internal_api_key.encode()
    ):
        raise HTTPException(status_code=403, detail="Missing or invalid internal API key")


class ExecuteRequest(BaseModel):
    problem_id: int = Field(ge=1)
    code: str = Field(min_length=1, max_length=50_000)
    scope: Literal["visible", "all"] = "all"


def fetch_problem(problem_id: int) -> dict:
    try:
        response = httpx.get(
            f"{settings.backend_url}/api/problems/{problem_id}/all-tests",
            headers={"X-Internal-Key": settings.internal_api_key},
            timeout=5,
        )
    except httpx.HTTPError as error:
        logger.error("Backend unreachable: %s", error)
        raise HTTPException(status_code=502, detail="Database API is unreachable") from error
    if response.status_code == 404:
        raise HTTPException(status_code=404, detail="Problem not found")
    if response.status_code != 200:
        logger.error("Backend replied %s", response.status_code)
        raise HTTPException(status_code=502, detail="Database API returned an error")
    return response.json()


@app.get("/api/health")
def health():
    try:
        found = subprocess.run(["docker", "image", "inspect", IMAGE],
                               capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        found = False
    if not found:
        raise HTTPException(status_code=503,
                            detail=f"Docker is not running or image '{IMAGE}' is missing")
    return {"status": "ok", "image": IMAGE}


@app.post("/api/execute", dependencies=[Depends(require_internal_key)])
def run_code(request: ExecuteRequest):
    problem = fetch_problem(request.problem_id)
    if not run_slots.acquire(timeout=settings.queue_timeout_seconds):
        raise HTTPException(status_code=503, detail="Judge is busy, please try again")
    try:
        return execute(
            request.code, problem["function_name"], problem["all_tests"],
            scope=request.scope,
            time_limit_ms=problem["time_limit_ms"],
            memory_limit_mb=problem["memory_limit_mb"],
        )
    finally:
        run_slots.release()
