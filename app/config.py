import os
import secrets
from typing import List
from pydantic import BaseModel, Field
from dotenv import load_dotenv

load_dotenv()

DEFAULT_COUNCIL_STATES = [
    "Tamil Nadu",
    "Delhi",
    "Kerala",
    "Assam",
    "Punjab",
    "Karnataka",
    "Maharashtra",
    "Uttar Pradesh",
    "West Bengal",
    "Gujarat",
]


def parse_council_states() -> List[str]:
    raw = os.getenv("COUNCIL_STATES", "").strip()
    if raw:
        items = [s.strip() for s in raw.split(",") if s.strip()]
        if len(items) >= 2:
            return items
    return list(DEFAULT_COUNCIL_STATES)


def parse_allowed_origins() -> List[str]:
    raw = os.getenv("ALLOWED_ORIGINS", "").strip()
    if not raw:
        return []
    return [s.strip() for s in raw.split(",") if s.strip()]


class Settings(BaseModel):
    port: int = Field(default_factory=lambda: int(os.getenv("PORT", "3000")))
    auth_mode: str = Field(default_factory=lambda: os.getenv("AUTH_MODE", "required").lower())
    llm_provider: str = Field(default_factory=lambda: os.getenv("LLM_PROVIDER", "openrouter").lower())
    llm_model: str = Field(default_factory=lambda: os.getenv("LLM_MODEL", "openai/gpt-6.1-sol-pro"))
    llm_api_key: str = Field(default_factory=lambda: os.getenv("LLM_API_KEY", ""))
    llm_stream: bool = Field(
        default_factory=lambda: os.getenv("LLM_STREAM", "true").lower() in ("true", "1", "yes")
    )
    llm_think: str = Field(default_factory=lambda: os.getenv("LLM_THINK", "auto"))
    show_reasoning: bool = Field(
        default_factory=lambda: os.getenv("SHOW_REASONING", os.getenv("LLM_SHOW_REASONING", "true")).lower() in ("true", "1", "yes")
    )
    public_url: str = Field(default_factory=lambda: os.getenv("PUBLIC_URL", "http://localhost:3000"))
    trust_proxy_tls: bool = Field(
        default_factory=lambda: os.getenv("TRUST_PROXY_TLS", "false").lower() in ("true", "1", "yes")
    )
    allowed_origins: List[str] = Field(default_factory=parse_allowed_origins)
    round_summaries: bool = Field(
        default_factory=lambda: os.getenv("ROUND_SUMMARIES", "false").lower() in ("true", "1", "yes")
    )
    user_round_control: bool = Field(
        default_factory=lambda: os.getenv("USER_ROUND_CONTROL", "true").lower() in ("true", "1", "yes")
    )
    moderator_max_steps: int = Field(default_factory=lambda: int(os.getenv("MODERATOR_MAX_STEPS", "16")), ge=2, le=64)
    council_concurrency: int = Field(default_factory=lambda: int(os.getenv("COUNCIL_CONCURRENCY", "6")), ge=1, le=32)
    rag_enabled: bool = Field(default_factory=lambda: os.getenv("RAG_ENABLED", "true").lower() in ("true", "1", "yes"))
    embedding_base_url: str = Field(default_factory=lambda: os.getenv("EMBEDDING_BASE_URL", "http://localhost:1234/v1"))
    embedding_model: str = Field(default_factory=lambda: os.getenv("EMBEDDING_MODEL", "text-embedding-nomic-embed-text-v1.5"))
    panel_size: int = Field(default_factory=lambda: int(os.getenv("PANEL_SIZE", "5")))
    rebuttal_size: int = Field(default_factory=lambda: int(os.getenv("REBUTTAL_SIZE", "3")))
    council_states: List[str] = Field(default_factory=parse_council_states)
    llm_timeout_ms: int = Field(default_factory=lambda: int(os.getenv("LLM_TIMEOUT_MS", "60000")))
    llm_stream_idle_timeout_ms: int = Field(
        default_factory=lambda: int(os.getenv("LLM_STREAM_IDLE_TIMEOUT_MS", "90000"))
    )
    key_encryption_secret: str = Field(
        default_factory=lambda: os.getenv(
            "KEY_ENCRYPTION_SECRET", secrets.token_hex(32)
        )
    )
    auth_db_path: str = Field(default_factory=lambda: os.getenv("AUTH_DB_PATH", "data/auth.sqlite3"))
    firebase_project_id: str = Field(default_factory=lambda: os.getenv("FIREBASE_PROJECT_ID", "llm-council-4da2d"))
    firebase_web_api_key: str = Field(
        default_factory=lambda: os.getenv("FIREBASE_WEB_API_KEY", "AIzaSyDIwGeB4nnmpb2Ufhh8AMNvw0OKFYi67gQ")
    )
    log_level: str = Field(default_factory=lambda: os.getenv("LOG_LEVEL", "info"))


settings = Settings()
