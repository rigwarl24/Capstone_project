import httpx

from config import settings


class ApiError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(f"{status}: {detail}")
        self.status = status
        self.detail = detail


_client = httpx.AsyncClient(timeout=10)


def _internal_headers() -> dict:
    return {"X-Internal-Key": settings.internal_api_key}


async def _request(method: str, url: str, **kwargs):
    try:
        response = await _client.request(method, url, **kwargs)
    except httpx.HTTPError as error:
        raise ApiError(502, "API unreachable") from error
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail", response.text)
        except ValueError:
            detail = response.text
        raise ApiError(response.status_code, str(detail))
    return response.json()


async def get_me(token: str) -> dict:
    """Check the JWT and return the profile (id, username, elo_rating, ...)."""
    return await _request(
        "GET", f"{settings.backend_url}/api/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )


async def create_match(player1: str, player2: str, game_mode: str) -> dict:
    return await _request(
        "POST", f"{settings.backend_url}/api/matches",
        headers=_internal_headers(),
        json={"player1_username": player1, "player2_username": player2,
              "game_mode": game_mode},
    )


async def get_problem(problem_id: int) -> dict:
    """Problem with the visible tests only (safe to send to players)."""
    return await _request("GET", f"{settings.backend_url}/api/problems/{problem_id}")


async def finish_match(match_id: int, winner_username: str | None = None,
                       abandoned: bool = False) -> dict:
    """Tell the API that the match is over (otherwise it stays in_progress)."""
    return await _request(
        "POST", f"{settings.backend_url}/api/matches/{match_id}/finish",
        headers=_internal_headers(),
        json={"winner_username": winner_username, "abandoned": abandoned},
    ) 


async def abandon_open_matches() -> dict:
    """Close the matches that were left open when the engine stopped."""
    return await _request(
        "POST", f"{settings.backend_url}/api/matches/abandon-open", headers=_internal_headers())


async def execute_code(problem_id: int, code: str, scope: str = "all") -> dict:
    try:
        response = await _client.post(
            f"{settings.sandbox_url}/api/execute",
            headers=_internal_headers(),
            json={"problem_id": problem_id, "code": code, "scope": scope},
            timeout=15,
        )
    except httpx.HTTPError as error:
        raise ApiError(502, "Sandbox unavailable") from error

    if response.status_code != 200:
        raise ApiError(
            response.status_code,
            f"Sandbox returned HTTP {response.status_code}",
        )

    try:
        result = response.json()
    except ValueError as error:
        raise ApiError(502, "Sandbox returned invalid JSON") from error
    if not isinstance(result, dict):
        raise ApiError(502, "Sandbox returned an invalid response")
    return result


async def close():
    await _client.aclose()