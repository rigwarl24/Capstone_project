from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"

class Settings(BaseSettings):
    internal_api_key: str
    backend_url: str = "http://127.0.0.1:8000"
    max_concurrent_runs: int = 4
    queue_timeout_seconds: float = 15

    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8")

settings = Settings()
