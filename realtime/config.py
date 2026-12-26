from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    internal_api_key: str
    backend_url: str = "http://127.0.0.1:8000"
    sandbox_url: str = "http://127.0.0.1:8001"
    match_duration_seconds: int = 300
    grace_period_seconds: int = 10

    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parent / ".env", env_file_encoding="utf-8"
    )


settings = Settings()