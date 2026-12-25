"""All settings live here and come from .env, so nothing is hard-coded."""

from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    llm_api_key: SecretStr = SecretStr("")  # SecretStr: never shown if printed
    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_model: str = "openai/gpt-oss-120b"
    llm_reasoning_effort: str = "low"  # leave empty for models that do not support it
    database_url: str = "postgresql://finreg:finreg_local@127.0.0.1:5433/finreg"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    redis_url: str = "redis://127.0.0.1:6380/0"
    storage_dir: Path = ROOT / "output" / "service"  # uploads and reports
    max_upload_mb: int = 20
    max_pages: int = 200


settings = Settings()
