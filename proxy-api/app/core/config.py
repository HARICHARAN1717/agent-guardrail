"""Environment-driven application configuration."""

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv


def _load_env_files() -> None:
    """Load local .env files if present without overriding existing env vars."""
    app_dir = Path(__file__).resolve().parents[2]  # proxy-api/
    repo_root = app_dir.parent
    for env_path in (app_dir / ".env", repo_root / ".env"):
        if env_path.is_file():
            load_dotenv(env_path, override=False)


def _require_env(name: str) -> str:
    """Return a required environment variable or raise a descriptive error."""
    value = os.getenv(name)
    if not value:
        raise RuntimeError(
            f"Missing required environment variable '{name}'. "
            "Configure it in the environment or a gitignored .env file."
        )
    return value


@dataclass(frozen=True)
class Settings:
    """Runtime settings loaded strictly from environment variables."""

    database_url: str
    redis_url: str
    proxy_port: int


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Load and cache application settings from environment variables."""
    _load_env_files()
    return Settings(
        database_url=_require_env("DATABASE_URL"),
        redis_url=_require_env("REDIS_URL"),
        proxy_port=int(os.getenv("PROXY_PORT", "8000")),
    )
