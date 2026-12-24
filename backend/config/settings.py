"""Settings, read from the environment or backend/.env."""

from functools import lru_cache
from pathlib import Path
from typing import List, Optional

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env", extra="ignore", case_sensitive=False, populate_by_name=True
    )

    db_path: Path = BACKEND_DIR / "data" / "keel.db"
    # Fill a brand-new database with the fictional demo portfolio.
    load_demo_data: bool = True

    # Without a key Keel still forecasts, plans and answers from its own data.
    # Any chat completions endpoint works. It is used before Anthropic if both
    # keys are set.
    llm_api_key: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("LLM_API_KEY", "GEMINI_API_KEY"))
    llm_base_url: str = GEMINI_URL
    llm_model: str = "gemini-3.5-flash-lite"
    # Optional: those models search the news through Tavily, with or without a key.
    tavily_api_key: Optional[str] = None
    anthropic_api_key: Optional[str] = None
    anthropic_model: str = "claude-sonnet-5-6"
    searches_per_agent: int = Field(
        default=4, ge=1, le=20,
        validation_alias=AliasChoices("SEARCHES_PER_AGENT", "ANTHROPIC_SEARCH_MAX_USES"))
    # Shipments the web agents look at per pass, riskiest first.
    agent_shipments_per_pass: int = Field(default=3, ge=1, le=50)

    # When set, every request that changes data or spends money must send it as
    # "Authorization: Bearer <key>". The web console adds it server-side.
    keel_api_key: Optional[str] = None
    # Refuse those requests altogether, for a public demo.
    read_only: bool = False
    requests_per_minute: int = Field(default=20, ge=1)
    cors_origins: str = ""

    # Hours between automatic monitoring passes. 0 turns the scheduler off.
    monitor_interval_hours: float = Field(default=0, ge=0)
    log_level: str = "INFO"

    @field_validator("db_path")
    @classmethod
    def _absolute(cls, value: Path) -> Path:
        # Relative paths are relative to the backend, whatever the cwd is.
        return value if value.is_absolute() else BACKEND_DIR / value

    @field_validator("anthropic_api_key", "llm_api_key", "tavily_api_key", "keel_api_key")
    @classmethod
    def _blank_is_unset(cls, value: Optional[str]) -> Optional[str]:
        value = (value or "").strip()
        return None if not value or "your-key" in value else value

    @property
    def llm_enabled(self) -> bool:
        # A public demo never spends the owner's quota.
        return not self.read_only and bool(self.llm_api_key or self.anthropic_api_key)

    @property
    def model(self) -> str:
        return self.llm_model if self.llm_api_key else self.anthropic_model

    @property
    def allowed_origins(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
