"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_csv(value: str | None, default: list[str]) -> list[str]:
    if not value:
        return default
    return [item.strip().lower() for item in value.split(",") if item.strip()]


@dataclass(frozen=True)
class Settings:
    app_name: str = "Capital — Gestão Patrimonial"
    gcp_project: str = field(
        default_factory=lambda: os.getenv("GCP_PROJECT", "annular-haven-371112")
    )
    # "firestore" (Google Cloud Firestore / Emulator) or "local" (file-backed NoSQL doc store)
    db_backend: str = field(
        default_factory=lambda: os.getenv("DB_BACKEND", "auto").strip().lower()
    )
    local_data_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv("LOCAL_DATA_DIR", str(BASE_DIR / "data" / "firestore_local"))
        )
    )
    firestore_database: str = field(
        default_factory=lambda: os.getenv("FIRESTORE_DATABASE", "(default)")
    )

    # Deployment environment
    is_cloud_run: bool = field(
        default_factory=lambda: bool(os.getenv("K_SERVICE", "").strip())
    )
    enable_api_docs: bool = field(
        default_factory=lambda: _parse_bool(
            os.getenv("ENABLE_API_DOCS"),
            default=not bool(os.getenv("K_SERVICE", "").strip()),
        )
    )

    # Authentication (Google Identity Services / OAuth2 ID Tokens)
    # "open" (any verified Google account gets its own isolated workspace) or "allowlist"
    access_mode: str = field(
        default_factory=lambda: os.getenv("ACCESS_MODE", "open").strip().lower()
    )
    google_client_id: str = field(
        default_factory=lambda: os.getenv("GOOGLE_CLIENT_ID", "").strip()
    )
    allowed_emails: list[str] = field(
        default_factory=lambda: _parse_csv(
            os.getenv("ALLOWED_EMAILS"),
            default=[],
        )
    )
    default_dev_email: str = field(
        default_factory=lambda: os.getenv("DEFAULT_DEV_EMAIL", "viniciusmayer@gmail.com")
        .strip()
        .lower()
    )
    demo_emails: list[str] = field(
        default_factory=lambda: _parse_csv(
            os.getenv("DEMO_EMAILS"),
            default=["eleonorvinicius@gmail.com"],
        )
    )
    session_secret: str = field(
        default_factory=lambda: _resolve_session_secret(BASE_DIR / "data" / ".session_secret")
    )
    session_ttl_hours: int = field(
        default_factory=lambda: int(os.getenv("SESSION_TTL_HOURS", "168"))
    )
    # Dev bypass is only enabled when explicitly requested or when GOOGLE_CLIENT_ID is empty in local dev
    dev_auth_bypass: bool = field(
        default_factory=lambda: _parse_bool(
            os.getenv("DEV_AUTH_BYPASS"),
            default=not bool(os.getenv("GOOGLE_CLIENT_ID", "").strip())
            and not bool(os.getenv("K_SERVICE", "").strip()),
        )
    )
    cookie_secure: bool = field(
        default_factory=lambda: _parse_bool(
            os.getenv("COOKIE_SECURE"),
            default=bool(os.getenv("K_SERVICE", "").strip()),
        )
    )
    max_upload_mb: int = field(
        default_factory=lambda: int(os.getenv("MAX_UPLOAD_MB", "5"))
    )
    rate_limit_enabled: bool = field(
        default_factory=lambda: _parse_bool(os.getenv("RATE_LIMIT_ENABLED"), default=True)
    )

    # Portfolio defaults (used for legacy CLI seed / fallback only)
    birth_year: int | None = field(
        default_factory=lambda: int(os.getenv("PORTFOLIO_BIRTH_YEAR"))
        if os.getenv("PORTFOLIO_BIRTH_YEAR", "").strip()
        else None
    )
    currency: str = "BRL"

    def validate_production(self) -> None:
        """Fail fast on unsafe settings in production (Cloud Run)."""
        if self.access_mode not in {"open", "allowlist"}:
            raise RuntimeError("ACCESS_MODE deve ser 'open' ou 'allowlist'.")
        if self.is_cloud_run:
            if self.dev_auth_bypass:
                raise RuntimeError("DEV_AUTH_BYPASS não pode ficar ativo em produção (Cloud Run).")
            if not self.google_client_id:
                raise RuntimeError("GOOGLE_CLIENT_ID é obrigatório em produção (Cloud Run).")
            if not self.cookie_secure:
                raise RuntimeError("COOKIE_SECURE deve ser true em produção (Cloud Run).")
            if self.access_mode == "allowlist" and not self.allowed_emails:
                raise RuntimeError("ALLOWED_EMAILS deve conter ao menos um e-mail autorizado quando ACCESS_MODE=allowlist.")
            if len(self.session_secret.strip()) < 32:
                raise RuntimeError("SESSION_SECRET deve ter pelo menos 32 caracteres em produção.")


def _resolve_session_secret(secret_path: Path) -> str:
    env_secret = os.getenv("SESSION_SECRET", "").strip()
    if env_secret:
        return env_secret
    if os.getenv("K_SERVICE", "").strip():
        return ""
    return _load_or_create_local_secret(secret_path)


def _load_or_create_local_secret(secret_path: Path) -> str:
    try:
        secret_path.parent.mkdir(parents=True, exist_ok=True)
        if secret_path.exists():
            val = secret_path.read_text(encoding="utf-8").strip()
            if len(val) >= 32:
                return val
        val = secrets.token_urlsafe(48)
        secret_path.write_text(val, encoding="utf-8")
        return val
    except OSError:
        return secrets.token_urlsafe(48)


settings = Settings()
