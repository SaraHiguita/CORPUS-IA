"""Application settings, loaded from backend/.env (never committed)."""

from __future__ import annotations

import base64
import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    environment: Literal["development", "test", "production"] = "development"
    app_name: str = "CORPUS AI"

    # MySQL (credentials created by scripts/setup-mysql.ps1)
    mysql_host: str = "localhost"
    mysql_port: int = 3306
    mysql_database: str = "corpus_ai"
    mysql_test_database: str = "corpus_ai_test"
    mysql_ssl_ca: str
    mysql_app_user: str
    mysql_app_password: SecretStr
    mysql_migrator_user: str
    mysql_migrator_password: SecretStr
    mysql_reader_user: str
    mysql_reader_password: SecretStr
    use_test_database: bool = False
    # Backups (phase 8, created by scripts/setup-backup.ps1). Optional: without them backups are off.
    mysql_backup_user: str | None = None
    mysql_backup_password: SecretStr | None = None
    mysql_restore_user: str | None = None
    mysql_restore_password: SecretStr | None = None
    mysql_restore_database: str = "corpus_ai_restore"
    mysql_bin_dir: Path = Path(r"C:\Program Files\MySQL\MySQL Server 8.4\bin")
    backup_encryption_key: SecretStr | None = None
    backup_dir: Path = Path(os.environ.get("LOCALAPPDATA", str(BACKEND_DIR))) / "CorpusAI" / "backups"
    backup_keep_days: int = 30      # verified backups older than this are deleted...
    backup_min_keep: int = 7        # ...but never fewer than this many verified ones

    # Tokens
    jwt_secret: SecretStr
    jwt_issuer: str = "corpus-ai"
    jwt_audience: str = "corpus-ai-web"
    access_token_minutes: int = 10
    mfa_challenge_minutes: int = 5
    refresh_idle_hours: int = 12
    session_max_days: int = 7

    # Field encryption keyring: "kid:base64key,kid2:base64key". First one encrypts.
    data_encryption_keys: SecretStr

    # Cookies / web
    cookie_secure: bool = True
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])
    max_body_bytes: int = 1_048_576

    # AI provider: Anthropic direct or OpenRouter (Anthropic-compatible Messages API).
    # Without a key the Anthropic SDK also accepts an `ant auth login` profile.
    anthropic_api_key: SecretStr | None = None
    anthropic_base_url: str | None = None
    openrouter_api_key: SecretStr | None = None
    openrouter_site_url: str | None = None
    openrouter_app_name: str | None = None
    ai_model: str = "anthropic/claude-sonnet-5.6"
    ai_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    ai_max_tokens: int = 64000
    ai_user_requests: int = 30          # per user ...
    ai_user_window_seconds: int = 300   # ... in this window
    ai_max_history_messages: int = 40
    ai_max_document_chunks: int = 6

    # Documents
    storage_dir: Path = Path(os.environ.get("LOCALAPPDATA", str(BACKEND_DIR))) / "CorpusAI" / "storage"
    max_upload_bytes: int = 20 * 1_048_576
    max_pdf_pages: int = 1000

    # Analytics (phase 4)
    max_dataset_rows: int = 200_000
    max_dataset_columns: int = 100
    analytics_query_timeout_ms: int = 10_000
    analytics_user_queries: int = 60        # per user ...
    analytics_user_window_seconds: int = 60  # ... in this window
    pdf_font_dir: Path = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"

    # Agents (phase 5)
    agent_max_tokens_per_turn: int = 16_000
    agent_run_seconds: int = 300            # wall clock per execution, delegations included
    agent_workers: int = 4                  # executions running at once on this server
    agent_user_active: int = 2              # unfinished executions per user
    agent_user_launches: int = 10           # launches per user ...
    agent_user_window_seconds: int = 600    # ... in this window
    agent_approval_hours: int = 24

    # Meetings (phase 6). Speech-to-text runs locally (faster-whisper); audio never leaves the server.
    stt_model: str = "small"
    stt_models_dir: Path = Path(os.environ.get("LOCALAPPDATA", str(BACKEND_DIR))) / "CorpusAI" / "models"
    stt_threads: int = 4
    max_media_bytes: int = 250 * 1_048_576       # uploaded audio/video
    max_transcript_bytes: int = 5 * 1_048_576    # uploaded VTT/SRT/TXT/DOCX transcript
    max_capture_chunk_bytes: int = 2_100_000     # one live chunk: up to ~60 s of 16 kHz mono PCM
    media_decode_timeout_seconds: int = 900
    meeting_ai_max_chars: int = 400_000          # transcript characters sent to the AI provider

    # Meeting platform connectors (phase 7). The OAuth redirect URI registered in each platform is
    # PUBLIC_APP_URL + /integraciones/callback.
    public_app_url: str = "http://localhost:5173"
    connector_timeout_seconds: float = 20.0
    connector_user_calls: int = 60           # platform calls per user ...
    connector_user_window_seconds: int = 300  # ... in this window

    # Brute-force protection and self-service signup
    login_max_failures: int = 5
    lockout_base_seconds: int = 60
    lockout_max_seconds: int = 3600
    ip_login_limit: int = 20
    ip_login_window_seconds: int = 300
    allow_public_signup: bool = True      # set False to allow only CLI bootstrap
    signup_max_per_ip: int = 5            # new organizations per IP ...
    signup_window_seconds: int = 3600     # ... in this window

    @field_validator("jwt_secret")
    @classmethod
    def _jwt_secret_strength(cls, v: SecretStr) -> SecretStr:
        if len(v.get_secret_value()) < 64:
            raise ValueError("JWT_SECRET must have at least 64 characters")
        return v

    @field_validator("data_encryption_keys")
    @classmethod
    def _keys_valid(cls, v: SecretStr) -> SecretStr:
        parse_keyring(v.get_secret_value())
        return v

    @field_validator("backup_encryption_key")
    @classmethod
    def _backup_key_valid(cls, v: SecretStr | None) -> SecretStr | None:
        if v is not None and len(base64.b64decode(v.get_secret_value())) != 32:
            raise ValueError("BACKUP_ENCRYPTION_KEY must be 32 bytes in base64 (AES-256)")
        return v

    @property
    def active_database(self) -> str:
        return self.mysql_test_database if self.use_test_database else self.mysql_database

    def keyring(self) -> dict[str, bytes]:
        return parse_keyring(self.data_encryption_keys.get_secret_value())

    def active_key_id(self) -> str:
        return self.data_encryption_keys.get_secret_value().split(",")[0].split(":")[0].strip()


def parse_keyring(raw: str) -> dict[str, bytes]:
    keys: dict[str, bytes] = {}
    for part in raw.split(","):
        kid, _, b64 = part.strip().partition(":")
        if not kid or not b64:
            raise ValueError("DATA_ENCRYPTION_KEYS must look like 'kid:base64key[,kid:base64key]'")
        key = base64.b64decode(b64)
        if len(key) != 32:
            raise ValueError(f"Encryption key '{kid}' must be 32 bytes (AES-256)")
        keys[kid] = key
    return keys


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
