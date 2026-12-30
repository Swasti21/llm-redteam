"""Settings shared by the target app and the testing framework (read from .env)."""
from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent
ProviderName = Literal["mock", "gemini", "ollama"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    llm_provider: ProviderName = "mock"
    judge_provider: ProviderName | None = None
    gemini_api_key: str = ""
    gemini_model: str = ""
    gemini_judge_model: str = ""
    ollama_host: str = "http://localhost:11434"
    ollama_model: str = ""
    ollama_judge_model: str = ""
    temperature: float | None = None
    defenses: Literal["off", "on"] = "off"
    allow_test_hooks: bool = True
    concurrency: int = 4
    requests_per_minute: int = 0
    max_retries: int = 3
    repeats: int = 1
    db_path: str = "data/redteam.db"
    tool_log_path: str = "data/tool_log.jsonl"

    @field_validator("judge_provider", "temperature", mode="before")
    @classmethod
    def empty_is_none(cls, value):
        return None if value == "" else value

    def path(self, value: str) -> Path:
        p = Path(value)
        return p if p.is_absolute() else ROOT / p

    def model_name(self, judge: bool = False) -> str:
        provider = (self.judge_provider or self.llm_provider) if judge else self.llm_provider
        if provider == "mock":
            return "mock-judge-v1" if judge else "mock-v1"
        main = getattr(self, f"{provider}_model")
        name = (getattr(self, f"{provider}_judge_model") or main) if judge else main
        if not name:
            raise ValueError(f"Set {provider.upper()}_MODEL in .env")
        return name
