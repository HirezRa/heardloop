"""Settings from environment variables. Secrets are SecretStr so they never show up in logs or reprs."""

import ipaddress
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Cloud AI_PROVIDER values bill usage and receive post text off this machine.
CLOUD_AI_PROVIDERS = frozenset({"openrouter", "openai", "anthropic"})
AI_PROVIDER_DEFAULT_BASE = {
    "openrouter": "https://openrouter.ai/api/v1",
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
}
_CLOUD_AI_PROVIDERS = CLOUD_AI_PROVIDERS  # alias for older imports in this module
_AI_PROVIDER_DEFAULT_BASE = AI_PROVIDER_DEFAULT_BASE


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    environment: str = Field(default="production", alias="APP_ENV")
    database_url: SecretStr = Field(alias="DATABASE_URL")
    token_key: SecretStr = Field(alias="HEARDLOOP_TOKEN_KEY")

    linkedin_client_id: str = Field(default="", alias="LINKEDIN_CLIENT_ID")
    linkedin_client_secret: SecretStr = Field(default=SecretStr(""), alias="LINKEDIN_CLIENT_SECRET")
    linkedin_redirect_uri: str = Field(default="", alias="LINKEDIN_REDIRECT_URI")
    # YYYYMM. LinkedIn supports each monthly version for at least a year; bump deliberately.
    linkedin_api_version: str = Field(default="202608", alias="LINKEDIN_API_VERSION")

    media_root: Path = Field(default=Path("/data/media"), alias="MEDIA_ROOT")
    worker_poll_seconds: float = Field(default=15.0, alias="WORKER_POLL_SECONDS", gt=0)
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    # Interface language: "en" (default, left-to-right) or "he" (Hebrew, right-to-left).
    ui_language: str = Field(default="en", alias="UI_LANGUAGE")

    # Links in e-mails and webhook payloads point here.
    app_base_url: str = Field(default="http://localhost:8380", alias="APP_BASE_URL")
    # The operator's own privacy notice and accessibility statement (templates: docs/PRIVACY.md and
    # docs/ACCESSIBILITY.md). Empty = the app links to the templates in the repository.
    privacy_url: str = Field(default="", alias="PRIVACY_URL")
    accessibility_url: str = Field(default="", alias="ACCESSIBILITY_URL")

    # E-mail notifications (optional). Empty SMTP_HOST = e-mail off, in-app notifications only.
    smtp_host: str = Field(default="", alias="SMTP_HOST")
    smtp_port: int = Field(default=587, alias="SMTP_PORT", gt=0, lt=65536)
    smtp_username: str = Field(default="", alias="SMTP_USERNAME")
    smtp_password: SecretStr = Field(default=SecretStr(""), alias="SMTP_PASSWORD")
    smtp_from: str = Field(default="", alias="SMTP_FROM")
    # starttls (port 587), ssl (port 465) or none (local relay only)
    smtp_security: str = Field(default="starttls", alias="SMTP_SECURITY")

    # Newest backup manifest, written by the backup service (mounted read-only). Empty = no backup status in
    # Settings and no staleness alerts.
    backup_manifest_path: str = Field(default="/backups/latest.json", alias="BACKUP_MANIFEST_PATH")
    # Encrypted download bundles and the "run backup now" trigger file (shared with the backup service).
    backup_staging_dir: str = Field(default="/data/staging", alias="BACKUP_STAGING_DIR")
    # Absolute directory of the PostgreSQL 17 client tools (pg_dump / pg_restore). Avoids the
    # distro ``pg_wrapper`` on PATH, which may point at a different major version.
    pg_bin_dir: str = Field(default="/usr/lib/postgresql/17/bin", alias="PG_BIN_DIR")
    # Largest ``.hlbackup`` file accepted for a restore upload (MB). The web container reads the same
    # variable for its own request-size limit on the upload path.
    backup_upload_max_mb: int = Field(default=4096, alias="BACKUP_UPLOAD_MAX_MB", ge=1, le=1_048_576)

    # Optional check for a newer GitHub release (worker every 12 h). Host is fixed to api.github.com.
    update_check: bool = Field(default=True, alias="UPDATE_CHECK")
    update_check_repo: str = Field(default="HirezRa/heardloop", alias="UPDATE_CHECK_REPO")
    update_check_token: SecretStr = Field(default=SecretStr(""), alias="UPDATE_CHECK_TOKEN")
    # Optional PEM of an organisation root CA for the update check only (TLS-inspecting proxies).
    # Empty = system trust store. LinkedIn, SMTP and webhooks are unaffected.
    extra_ca_cert_file: str = Field(default="", alias="EXTRA_CA_CERT_FILE")

    # Optional AI writing assistant. Empty AI_BASE_URL (and no cloud AI_PROVIDER default) = off.
    # Post text is sent to that server when someone uses the assistant; prefer a host you run yourself.
    # AI_PROVIDER picks the /chat/completions request shape (see heardloop.ai_assist.build_request).
    # Example local: AI_PROVIDER=ollama, AI_BASE_URL=http://ollama:11434/v1, AI_MODEL=llama3.1:8b
    ai_provider: str = Field(default="ollama", alias="AI_PROVIDER")
    ai_base_url: str = Field(default="", alias="AI_BASE_URL")
    ai_model: str = Field(default="", alias="AI_MODEL")
    ai_api_key: SecretStr = Field(default=SecretStr(""), alias="AI_API_KEY")
    # Optional; required by some Anthropic organisation keys on the OpenAI-compat endpoint.
    ai_anthropic_workspace_id: str = Field(default="", alias="AI_ANTHROPIC_WORKSPACE_ID")
    # Both timeouts must stay under nginx ``location ^~ /api/v1/ai/`` proxy_read_timeout (180s).
    ai_timeout_seconds: float = Field(default=60.0, alias="AI_TIMEOUT_SECONDS", gt=0, le=170)
    ai_check_timeout_seconds: float = Field(default=120.0, alias="AI_CHECK_TIMEOUT_SECONDS", gt=0, le=170)

    # Activity log: clear the IP address of entries older than this many days (hourly, by the worker).
    # 0 = keep them until the owner purges the log.
    audit_ip_retention_days: int = Field(default=90, alias="AUDIT_IP_RETENTION_DAYS", ge=0, le=3650)

    # Sessions. Browsers accept Secure cookies on http://localhost, so keep this on.
    cookie_secure: bool = Field(default=True, alias="COOKIE_SECURE")
    session_idle_hours: int = Field(default=12, alias="SESSION_IDLE_HOURS", gt=0)
    session_absolute_days: int = Field(default=7, alias="SESSION_ABSOLUTE_DAYS", gt=0)

    @field_validator("backup_manifest_path", mode="before")
    @classmethod
    def _backup_manifest_path(cls, v: object) -> object:
        return "" if v is None else str(v).strip()

    @field_validator("backup_upload_max_mb", mode="before")
    @classmethod
    def _backup_upload_max_mb(cls, v: object) -> object:
        if v is None or (isinstance(v, str) and (not v.strip() or v.strip().startswith("<"))):
            return 4096
        return v

    @field_validator("update_check", mode="before")
    @classmethod
    def _update_check(cls, v: object) -> object:
        if v is None or (isinstance(v, str) and (not v.strip() or v.strip().startswith("<"))):
            return True
        if isinstance(v, bool):
            return v
        return str(v).strip().lower() in ("1", "true", "yes", "on")

    @field_validator("update_check_repo", mode="before")
    @classmethod
    def _update_check_repo(cls, v: object) -> object:
        value = "" if v is None else str(v).strip()
        if not value or value.startswith("<"):
            return "HirezRa/heardloop"
        if not re.fullmatch(r"^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$", value):
            raise ValueError("UPDATE_CHECK_REPO must look like owner/repo")
        return value

    @field_validator("update_check_token", mode="before")
    @classmethod
    def _update_check_token(cls, v: object) -> object:
        return "" if v is None or (isinstance(v, str) and v.strip().startswith("<")) else v

    @field_validator("extra_ca_cert_file", mode="before")
    @classmethod
    def _extra_ca_cert_file(cls, v: object) -> object:
        if v is None:
            return ""
        text = str(v).strip()
        return "" if not text or text.startswith("<") else text

    @field_validator("linkedin_client_id", "linkedin_redirect_uri", mode="before")
    @classmethod
    def _drop_placeholder(cls, v: object) -> object:
        # .env.example ships "<client-id>"-style placeholders; treat them as "not set".
        return "" if isinstance(v, str) and v.strip().startswith("<") else v

    @field_validator("ui_language", mode="before")
    @classmethod
    def _ui_language(cls, v: object) -> object:
        value = str(v or "").strip().lower()
        if not value or value.startswith("<"):
            return "en"
        if value not in ("en", "he"):
            raise ValueError("UI_LANGUAGE must be 'en' or 'he'")
        return value

    @field_validator("linkedin_redirect_uri")
    @classmethod
    def _check_redirect(cls, v: str) -> str:
        if not v:
            return v
        from urllib.parse import urlparse

        u = urlparse(v)
        local = u.hostname in ("localhost", "127.0.0.1")
        if u.scheme not in ("https", "http") or (u.scheme == "http" and not local):
            raise ValueError("LINKEDIN_REDIRECT_URI must use https (http only for localhost)")
        if u.path != "/api/v1/linkedin/callback":
            raise ValueError("LINKEDIN_REDIRECT_URI path must be /api/v1/linkedin/callback")
        return v

    @field_validator("smtp_host", "smtp_username", "smtp_from", mode="before")
    @classmethod
    def _drop_smtp_placeholder(cls, v: object) -> object:
        return "" if v is None or (isinstance(v, str) and v.strip().startswith("<")) else str(v).strip()

    @field_validator("smtp_password", mode="before")
    @classmethod
    def _drop_smtp_secret_placeholder(cls, v: object) -> object:
        return "" if v is None or (isinstance(v, str) and v.strip().startswith("<")) else v

    @field_validator("smtp_port", mode="before")
    @classmethod
    def _smtp_port(cls, v: object) -> object:
        return (
            587 if v is None or (isinstance(v, str) and (not v.strip() or v.strip().startswith("<"))) else v
        )

    @field_validator("smtp_security", mode="before")
    @classmethod
    def _smtp_security(cls, v: object) -> object:
        value = str(v or "").strip().lower()
        if not value or value.startswith("<"):
            return "starttls"
        if value not in ("starttls", "ssl", "none"):
            raise ValueError("SMTP_SECURITY must be starttls, ssl or none")
        return value

    @field_validator("privacy_url", "accessibility_url", mode="before")
    @classmethod
    def _public_page_url(cls, v: object) -> object:
        value = str(v or "").strip()
        if not value or value.startswith("<"):
            return ""
        if not re.fullmatch(r"https?://[^\s\"'<>]+", value):
            raise ValueError("PRIVACY_URL / ACCESSIBILITY_URL must be an http(s) address")
        return value

    @field_validator("app_base_url", mode="before")
    @classmethod
    def _base_url(cls, v: object) -> object:
        value = str(v or "").strip().rstrip("/")
        if not value or value.startswith("<"):
            return "http://localhost:8380"
        if not re.match(r"^https?://[^/\s]+$", value):
            raise ValueError("APP_BASE_URL must look like https://example.com (no path)")
        return value

    @field_validator("ai_provider", mode="before")
    @classmethod
    def _ai_provider(cls, v: object) -> object:
        value = "" if v is None else str(v).strip().lower()
        if not value or value.startswith("<"):
            return "ollama"
        if value not in ("ollama", "openrouter", "openai", "anthropic"):
            raise ValueError("AI_PROVIDER must be ollama, openrouter, openai, or anthropic")
        return value

    @field_validator("ai_base_url", mode="before")
    @classmethod
    def _ai_base_url(cls, v: object) -> object:
        value = str(v or "").strip().rstrip("/")
        if not value or value.startswith("<"):
            return ""
        # Scheme, host, optional port and path; no user info, query or fragment (the key goes in AI_API_KEY).
        if not re.fullmatch(r"https?://[A-Za-z0-9.\-\[\]:]+(/[A-Za-z0-9._~\-/]*)?", value):
            raise ValueError("AI_BASE_URL must look like http://host:port/v1 (no user info or query)")
        return value

    @field_validator("ai_model", mode="before")
    @classmethod
    def _ai_model(cls, v: object) -> object:
        value = str(v or "").strip()
        if value.startswith("<"):
            return ""
        if value and not re.fullmatch(r"[A-Za-z0-9._:/\-@]{1,200}", value):
            raise ValueError("AI_MODEL must be a model name such as llama3.1:8b")
        return value

    @field_validator("ai_api_key", mode="before")
    @classmethod
    def _drop_ai_key_placeholder(cls, v: object) -> object:
        return "" if isinstance(v, str) and v.strip().startswith("<") else v

    @field_validator("ai_anthropic_workspace_id", mode="before")
    @classmethod
    def _ai_anthropic_workspace_id(cls, v: object) -> object:
        value = "" if v is None else str(v).strip()
        if not value or value.startswith("<"):
            return ""
        if not re.fullmatch(r"[A-Za-z0-9_\-]{1,128}", value):
            raise ValueError("AI_ANTHROPIC_WORKSPACE_ID must be a workspace id from the Anthropic console")
        return value

    @model_validator(mode="after")
    def _ai_settings_consistent(self) -> "Settings":
        base = self.ai_effective_base_url
        if base and not self.ai_model:
            raise ValueError("AI_MODEL is required when the AI assistant is configured")
        needs_key = self.ai_provider in _CLOUD_AI_PROVIDERS and self.ai_model
        if needs_key and not self.ai_api_key.get_secret_value():
            raise ValueError(f"AI_API_KEY is required when AI_PROVIDER={self.ai_provider}")
        if self.ai_anthropic_workspace_id and self.ai_provider != "anthropic":
            raise ValueError("AI_ANTHROPIC_WORKSPACE_ID is only used with AI_PROVIDER=anthropic")
        return self

    @property
    def ai_effective_base_url(self) -> str:
        """Configured base URL, or the documented default for a cloud provider."""
        if self.ai_base_url:
            return self.ai_base_url
        return _AI_PROVIDER_DEFAULT_BASE.get(self.ai_provider, "")

    @property
    def ai_is_cloud(self) -> bool:
        return self.ai_provider in _CLOUD_AI_PROVIDERS

    @property
    def ai_configured(self) -> bool:
        if not self.ai_model or not self.ai_effective_base_url:
            return False
        return not (self.ai_is_cloud and not self.ai_api_key.get_secret_value())

    @property
    def ai_host(self) -> str | None:
        """host[:port] of the AI server, shown to writers so they know where the text goes."""
        if not self.ai_configured:
            return None
        return urlparse(self.ai_effective_base_url).netloc or None

    def config_warnings(self) -> list[str]:
        """Settings that are unsafe outside a developer's machine. Logged at start-up, shown to owners."""
        warnings: list[str] = []
        if self.is_development and not _is_loopback(urlparse(self.app_base_url).hostname):
            # /api/docs and the demo seed are open in development mode.
            warnings.append("development_mode")
        if self.ai_configured and self.ai_is_cloud:
            warnings.append("ai_cloud_provider")
        ai = urlparse(self.ai_effective_base_url) if self.ai_configured else None
        if (
            ai is not None
            and ai.scheme == "http"
            and self.ai_api_key.get_secret_value()
            and not _is_same_machine(ai.hostname)
        ):
            warnings.append("ai_key_over_http")
        return warnings

    @field_validator("linkedin_client_secret", mode="before")
    @classmethod
    def _drop_secret_placeholder(cls, v: object) -> object:
        return "" if isinstance(v, str) and v.strip().startswith("<") else v

    @field_validator("linkedin_api_version", mode="before")
    @classmethod
    def _api_version(cls, v: object) -> object:
        if v is None or (isinstance(v, str) and (not v.strip() or v.strip().startswith("<"))):
            return "202608"
        if not re.fullmatch(r"\d{6}", str(v).strip()):
            raise ValueError("LINKEDIN_API_VERSION must be YYYYMM")
        return str(v).strip()

    @property
    def linkedin_configured(self) -> bool:
        return bool(self.linkedin_client_id and self.linkedin_client_secret.get_secret_value())

    @model_validator(mode="after")
    def _no_plaintext_smtp_login(self) -> "Settings":
        if self.smtp_security == "none" and self.smtp_username:
            raise ValueError(
                "SMTP_SECURITY=none cannot be used with SMTP_USERNAME (password would be sent in clear)"
            )
        return self

    @property
    def email_configured(self) -> bool:
        return bool(self.smtp_host and self.smtp_from)

    @property
    def is_development(self) -> bool:
        return self.environment.lower() == "development"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # values come from the environment


def _is_loopback(host: str | None) -> bool:
    if not host:
        return False
    if host.lower() == "localhost" or host.lower().endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _is_same_machine(host: str | None) -> bool:
    """Loopback, the Docker host, or a compose service name (no dot): traffic does not cross a network."""
    if not host:
        return False
    docker_host = "host.docker.internal"  # privacy-allow: Docker Desktop's generic name for the host
    return _is_loopback(host) or host.lower() == docker_host or ("." not in host and ":" not in host)
