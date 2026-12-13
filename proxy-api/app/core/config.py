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


def _parse_csv(raw: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in raw.split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    """Runtime settings loaded strictly from environment variables."""

    database_url: str
    redis_url: str
    proxy_port: int
    simulator_provider: str
    anvil_rpc_url: str
    simulator_timeout_seconds: float
    tenderly_access_key: str
    tenderly_account: str
    tenderly_project: str
    signer_provider: str
    aws_kms_key_id: str
    aws_region: str
    turnkey_organization_id: str
    turnkey_api_public_key: str
    turnkey_sign_with: str
    cors_origins: tuple[str, ...]
    slack_webhook_url: str
    telegram_bot_token: str
    telegram_chat_id: str


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Load and cache application settings from environment variables."""
    _load_env_files()
    return Settings(
        database_url=_require_env("DATABASE_URL"),
        redis_url=_require_env("REDIS_URL"),
        proxy_port=int(os.getenv("PROXY_PORT", "8000")),
        simulator_provider=os.getenv("SIMULATOR_PROVIDER", "anvil").strip().lower(),
        anvil_rpc_url=os.getenv("ANVIL_RPC_URL", "http://localhost:8545").strip(),
        simulator_timeout_seconds=float(os.getenv("SIMULATOR_TIMEOUT_SECONDS", "5.0")),
        tenderly_access_key=os.getenv("TENDERLY_ACCESS_KEY", "").strip(),
        tenderly_account=os.getenv("TENDERLY_ACCOUNT", "").strip(),
        tenderly_project=os.getenv("TENDERLY_PROJECT", "").strip(),
        signer_provider=os.getenv("SIGNER_PROVIDER", "local_ephemeral").strip().lower(),
        aws_kms_key_id=os.getenv("AWS_KMS_KEY_ID", "").strip(),
        aws_region=os.getenv("AWS_REGION", "").strip(),
        turnkey_organization_id=os.getenv("TURNKEY_ORGANIZATION_ID", "").strip(),
        turnkey_api_public_key=os.getenv("TURNKEY_API_PUBLIC_KEY", "").strip(),
        turnkey_sign_with=os.getenv("TURNKEY_SIGN_WITH", "").strip(),
        cors_origins=_parse_csv(
            os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000")
        ),
        slack_webhook_url=os.getenv("SLACK_WEBHOOK_URL", "").strip(),
        telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
        telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", "").strip(),
    )
