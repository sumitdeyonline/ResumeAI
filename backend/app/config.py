"""Centralized application settings and model pricing tables."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


# USD per 1M tokens (input, output)
MODEL_PRICING_PER_MILLION: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gemini-2.0-flash": (0.10, 0.40),
    "gemini-1.5-flash": (0.075, 0.30),
    "gemini-1.5-pro": (1.25, 5.00),
    "llama3.2": (0.0, 0.0),
    "local-rag-synthesizer": (0.0, 0.0),
}


class Settings(BaseSettings):
    """Environment-driven settings for ResumeAI backend."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM Provider
    llm_provider: Literal["auto", "local", "openai", "gemini", "ollama"] = "auto"
    llm_model: str = ""

    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    openai_embedding_model: str = "text-embedding-3-small"

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.0-flash"
    gemini_embedding_model: str = "text-embedding-004"

    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"

    # Harness budgets & reliability
    max_context_tokens: int = Field(default=2400, ge=256, le=32000)
    compaction_threshold_tokens: int = Field(default=1200, ge=200, le=16000)
    recent_window_turns: int = Field(default=4, ge=1, le=20)
    verification_min_score: float = Field(default=0.65, ge=0.0, le=1.0)
    max_verification_retries: int = Field(default=2, ge=0, le=5)

    # Sandbox
    sandbox_mode: Literal["subprocess", "docker"] = "subprocess"
    sandbox_timeout_seconds: int = Field(default=5, ge=1, le=30)
    sandbox_max_memory_mb: int = Field(default=128, ge=32, le=1024)
    sandbox_docker_image: str = "resumeai-sandbox:latest"

    # Security & Auth
    auth_mode: Literal["hybrid", "auth0", "local"] = "auth0"
    auth0_domain: str = ""
    auth0_client_id: str = ""
    auth0_audience: str = ""
    auth0_algorithms: str = "RS256"
    auth0_roles_claim: str = "https://resumeai.app/roles"
    auth0_owner_emails: str = ""

    jwt_secret: str = "resumeai-dev-secret-change-in-production-7f9a2b4c8e1d"
    jwt_expire_minutes: int = 480
    api_key_header: str = "X-API-Key"
    rate_limit_requests_per_minute: int = 60
    default_owner_username: str = "owner"
    default_owner_password: str = "resumeai-owner-pass"
    default_reviewer_username: str = "reviewer"
    default_reviewer_password: str = "resumeai-reviewer-pass"

    # Observability
    otel_service_name: str = "resumeai-rag-harness"
    otel_exporter_otlp_endpoint: str = ""
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = "https://cloud.langfuse.com"

    # Storage & CORS
    database_path: str = "data/resumeai.db"
    upload_dir: str = "data/uploads"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    @property
    def backend_root(self) -> Path:
        return Path(__file__).resolve().parent.parent

    @property
    def resolved_db_path(self) -> Path:
        p = Path(self.database_path)
        if not p.is_absolute():
            p = self.backend_root / p
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def resolved_upload_dir(self) -> Path:
        p = Path(self.upload_dir)
        if not p.is_absolute():
            p = self.backend_root / p
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def auth0_enabled(self) -> bool:
        return bool(self.auth0_domain.strip() and self.auth0_audience.strip())

    @property
    def auth0_issuer(self) -> str:
        dom = self.auth0_domain.strip().removeprefix("https://").removeprefix("http://").rstrip("/")
        return f"https://{dom}/" if dom else ""

    @property
    def auth0_jwks_url(self) -> str:
        return f"{self.auth0_issuer}.well-known/jwks.json" if self.auth0_issuer else ""

    @property
    def auth0_algorithm_list(self) -> list[str]:
        return [a.strip() for a in self.auth0_algorithms.split(",") if a.strip()] or ["RS256"]

    @property
    def auth0_owner_email_set(self) -> set[str]:
        return {e.strip().lower() for e in self.auth0_owner_emails.split(",") if e.strip()}

    def estimate_cost_usd(self, model: str, prompt_tokens: int, completion_tokens: int) -> float:
        in_price, out_price = MODEL_PRICING_PER_MILLION.get(model, (0.10, 0.40))
        return round((prompt_tokens * in_price + completion_tokens * out_price) / 1_000_000.0, 6)


@lru_cache
def get_settings() -> Settings:
    return Settings()
