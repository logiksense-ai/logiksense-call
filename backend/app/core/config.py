"""Typed application settings.

Every value the platform depends on is declared here with an explicit type and,
where the platform cannot operate safely without it, a fail-fast validator.
Nothing reads ``os.getenv`` outside this module.
"""
from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]

Environment = Literal["local", "staging", "production"]


def _split_csv(value: object) -> list[str]:
    """Accept a JSON array or a comma-separated string for list-valued settings."""
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value).strip()
    if text.startswith("["):
        try:
            return [str(item).strip() for item in json.loads(text) if str(item).strip()]
        except json.JSONDecodeError:
            pass
    return [part.strip() for part in text.split(",") if part.strip()]


#: Which dotenv file to load, if any. Defaults to ``backend/.env``; set
#: ``ENV_FILE`` to another path to read a mounted secrets file instead, or to
#: an empty string to read none at all. The test suite sets it empty, without
#: which the suite's behaviour depends on whichever credentials a developer
#: happens to have configured locally — six campaign tests passed here and
#: failed on a clean checkout for exactly that reason.
_ENV_FILE = os.getenv("ENV_FILE", str(BACKEND_DIR / ".env")) or None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ------------------------------------------------------------------ core
    environment: Environment = "local"
    service_name: str = "outcalling-api"
    log_level: str = "INFO"
    port: int = 8000

    # -------------------------------------------------------------- database
    database_url: str = Field(default="")
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_pool_recycle_seconds: int = 1800
    db_statement_timeout_ms: int = 15_000

    # ------------------------------------------------------------------ auth
    jwt_secret: SecretStr = SecretStr("")
    jwt_algorithm: str = "HS256"
    jwt_access_expire_minutes: int = 30
    refresh_token_expire_days: int = 14
    password_min_length: int = 10

    # Fernet keys, newest first. Generate with:
    #   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    credential_encryption_keys: Annotated[list[str], NoDecode] = Field(default_factory=list)

    # ------------------------------------------------------------------ http
    cors_allowed_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    public_base_url: str = ""
    frontend_base_url: str = "http://localhost:8080"

    # --------------------------------------------------------- rate limiting
    redis_url: str = ""
    rate_limit_enabled: bool = True

    # ---------------------------------------------------------------- egress
    # Hosts the server may be directed to call by user-supplied configuration
    # (contact-source imports, customer webhooks). Empty means "deny all",
    # which is the safe default: SSRF is only possible through this surface.
    outbound_http_allowed_hosts: Annotated[list[str], NoDecode] = Field(default_factory=list)
    outbound_http_timeout_seconds: float = 15.0
    outbound_http_max_bytes: int = 8 * 1024 * 1024

    # --------------------------------------------------------------- carrier
    twilio_account_sid: str = ""
    twilio_auth_token: SecretStr = SecretStr("")
    twilio_api_key: str = ""
    twilio_api_secret: SecretStr = SecretStr("")
    twilio_twiml_app_sid: str = ""

    telnyx_api_key: SecretStr = SecretStr("")

    crazytel_api_key: SecretStr = SecretStr("")

    signalwire_space_url: str = ""
    signalwire_project_id: str = ""
    signalwire_api_token: SecretStr = SecretStr("")
    signalwire_signing_key: SecretStr = SecretStr("")
    signalwire_webhook_secret: SecretStr = SecretStr("")

    # Vapi's SIP ingress for bring-your-own numbers: a carrier routes an
    # inbound DID here for the assistant to answer. Region-specific (EU
    # organisations use sip.eu.vapi.ai), so it is configuration, not a constant.
    vapi_sip_host: str = "sip.vapi.ai"
    #: The language model the platform's Vapi assistants think with. A
    #: deployment setting rather than a per-process one: the organisation
    #: writes what the agent says, not which model reads it.
    vapi_assistant_model_provider: str = "openai"
    vapi_assistant_model: str = "gpt-4o"

    # ------------------------------------------------------------------ voice
    #: Optional platform-level ElevenLabs key, used only to *browse* the stock
    #: voice catalogue for organisations that have not connected one of their
    #: own. Speech itself is rendered and billed by the voice engine, never
    #: here. An organisation needs its own key only to use its own voices.
    elevenlabs_api_key: SecretStr = SecretStr("")

    # -------------------------------------------------------- voice runtime
    #: The platform's own voice engine: a LiveKit server (self-hosted) that
    #: carries media, and agent workers (``agent-runtime/``) that run the
    #: conversation. ``livekit_url`` is how this API reaches the server;
    #: ``livekit_public_url`` is how a browser does, and differs behind NAT or
    #: a load balancer.
    livekit_url: str = ""
    livekit_public_url: str = ""
    livekit_api_key: str = ""
    livekit_api_secret: SecretStr = SecretStr("")
    #: The name agent workers register under; dispatch is explicit, so a
    #: worker only ever receives the sessions it was asked to run.
    livekit_agent_name: str = "voice-agent"
    #: Outbound SIP trunk pre-provisioned on the LiveKit server, for numbers
    #: whose carrier is not a trunk of the organisation's own (a platform
    #: Twilio/Telnyx number). Numbers on an organisation's trunk dial through
    #: that trunk directly.
    livekit_sip_outbound_trunk_id: str = ""
    #: Shared with the agent workers, which sign every request they make to
    #: the runtime API with it. Generate with ``openssl rand -hex 32``.
    runtime_shared_secret: SecretStr = SecretStr("")
    #: How long a test session in the browser may run, in seconds.
    runtime_test_session_seconds: int = 600
    #: The longest a call on the built-in engine may run when nothing more
    #: specific is set, in seconds. A ceiling against a call that never ends.
    runtime_max_call_seconds: int = 1800

    # ------------------------------------------------------------ recordings
    #: S3-compatible object store for call recordings made by the built-in
    #: engine: Cloudflare R2 in production (endpoint
    #: ``https://<account>.r2.cloudflarestorage.com``, region ``auto``), any
    #: S3 API locally. The media server's recorder writes to it directly; this
    #: API only reads back, signs, and deletes.
    recording_storage_endpoint: str = ""
    recording_storage_bucket: str = ""
    recording_storage_region: str = "auto"
    recording_storage_access_key: str = ""
    recording_storage_secret_key: SecretStr = SecretStr("")
    #: How the media server reaches the store, when it differs from how this
    #: API does (a container network name locally). Defaults to the endpoint.
    recording_storage_recorder_endpoint: str = ""

    # ----------------------------------------------------------------- email
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_use_tls: bool = True
    email_from: str = "no-reply@localhost"

    # -------------------------------------------------------------- dialling
    #: Per connected minute on a managed (invoiced) account, for the invoice.
    #: Self-serve accounts are priced by their plan instead.
    call_credit_cost: float = 0.50
    dialer_enabled: bool = True
    dialer_poll_interval_seconds: float = 2.0
    dialer_batch_size: int = 25
    dialer_max_concurrent_calls: int = 20

    # Automatic caller-ID rotation. Evaluated on its own cadence, not every
    # dialer tick: scoring every number is cheap but not free, and reputation
    # moves over hours, not seconds. The daily cap exists because a rotation
    # buys a number — a misconfigured threshold must not be able to spend an
    # organisation's carrier balance overnight.
    rotation_interval_seconds: int = 900
    #: How long a staff member's device rings for a human call before the
    #: platform gives up and tells the caller (inbound) or the agent (outbound).
    human_call_ring_timeout_seconds: int = 25
    rotation_max_per_tenant_per_day: int = 2

    # Outbound webhook delivery. Attempts are spaced by exponential backoff
    # with jitter from the base delay up to the ceiling; after the maximum the
    # delivery is marked failed and left for an operator to redeliver.
    webhook_max_attempts: int = 8
    webhook_backoff_base_seconds: int = 30
    webhook_backoff_max_seconds: int = 21600
    webhook_timeout_seconds: float = 10.0

    # Rules. A ceiling per organisation, because every rule is evaluated on
    # every matching event inside the transaction that produced it.
    automation_max_rules_per_tenant: int = 50

    # --------------------------------------------------------------- billing
    # Self-serve plans and prepaid credit are sold through Stripe. Without a
    # key the platform still meters usage; only buying is unavailable.
    stripe_secret_key: SecretStr = SecretStr("")
    stripe_webhook_secret: SecretStr = SecretStr("")
    #: Prepaid credit a customer can buy, in whole units of the plan currency.
    billing_topup_amounts: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["20", "50", "100"])
    #: Days calling continues after a renewal fails, before it pauses.
    billing_grace_days: int = 3
    #: Minutes of extra usage held from credit when a call over the plan's
    #: minutes starts; the call's real length is settled when it ends.
    billing_overage_hold_minutes: int = 5

    # ---------------------------------------------------------- normalisers
    @field_validator(
        "cors_allowed_origins",
        "credential_encryption_keys",
        "outbound_http_allowed_hosts",
        "billing_topup_amounts",
        mode="before",
    )
    @classmethod
    def _csv_lists(cls, value: object) -> list[str]:
        return _split_csv(value)

    @field_validator("database_url", mode="before")
    @classmethod
    def _normalise_database_url(cls, value: object) -> str:
        url = str(value or "").strip()
        if url.startswith("postgres://"):
            url = url.replace("postgres://", "postgresql://", 1)
        return url

    @field_validator("public_base_url", "frontend_base_url", mode="before")
    @classmethod
    def _strip_trailing_slash(cls, value: object) -> str:
        return str(value or "").strip().rstrip("/")

    @field_validator("outbound_http_allowed_hosts")
    @classmethod
    def _lowercase_hosts(cls, value: list[str]) -> list[str]:
        return [host.lower().lstrip(".") for host in value]

    # ------------------------------------------------------- cross-field bar
    @model_validator(mode="after")
    def _enforce_operational_floor(self) -> "Settings":
        missing: list[str] = []

        if not self.jwt_secret.get_secret_value():
            missing.append("JWT_SECRET")
        elif len(self.jwt_secret.get_secret_value()) < 32:
            raise ValueError("JWT_SECRET must be at least 32 characters (openssl rand -hex 32).")

        if not self.credential_encryption_keys:
            missing.append("CREDENTIAL_ENCRYPTION_KEYS")

        if not self.database_url:
            missing.append("DATABASE_URL")
        elif self.is_production and self.database_url.startswith("sqlite"):
            raise ValueError(
                "SQLite is not a supported production database. Set DATABASE_URL to PostgreSQL."
            )

        if self.is_production and not self.cors_allowed_origins:
            missing.append("CORS_ALLOWED_ORIGINS")

        if missing:
            raise ValueError(
                "Missing required configuration: "
                + ", ".join(sorted(missing))
                + ". See backend/.env.example."
            )
        return self

    # ---------------------------------------------------------- conveniences
    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def signalwire_configured(self) -> bool:
        return bool(
            self.signalwire_space_url
            and self.signalwire_project_id
            and self.signalwire_api_token.get_secret_value()
        )

    @property
    def twilio_rest_configured(self) -> bool:
        return bool(self.twilio_account_sid and self.twilio_auth_token.get_secret_value())

    @property
    def twilio_voice_sdk_configured(self) -> bool:
        return bool(
            self.twilio_account_sid
            and self.twilio_api_key
            and self.twilio_api_secret.get_secret_value()
            and self.twilio_twiml_app_sid
        )

    @property
    def telnyx_configured(self) -> bool:
        return bool(self.telnyx_api_key.get_secret_value())

    @property
    def crazytel_configured(self) -> bool:
        return bool(self.crazytel_api_key.get_secret_value())

    @property
    def elevenlabs_configured(self) -> bool:
        return bool(self.elevenlabs_api_key.get_secret_value())

    @property
    def platform_voice_configured(self) -> bool:
        """The platform's own engine can run calls: media server reachable and
        workers able to authenticate back to this API."""
        return bool(
            self.livekit_url
            and self.livekit_api_key
            and self.livekit_api_secret.get_secret_value()
            and self.runtime_shared_secret.get_secret_value()
        )

    @property
    def stripe_configured(self) -> bool:
        """Plans and credit can be bought; both secrets are needed, because a
        payment that cannot be confirmed by webhook is never credited."""
        return bool(
            self.stripe_secret_key.get_secret_value() and self.stripe_webhook_secret.get_secret_value()
        )

    @property
    def topup_amounts(self) -> list[int]:
        """The credit packs offered, smallest first; malformed entries dropped."""
        amounts = {int(value) for value in self.billing_topup_amounts if str(value).strip().isdigit()}
        return sorted(amount for amount in amounts if amount > 0)

    @property
    def recordings_configured(self) -> bool:
        """Calls on the built-in engine can be recorded and played back."""
        return bool(
            self.platform_voice_configured
            and self.recording_storage_endpoint
            and self.recording_storage_bucket
            and self.recording_storage_access_key
            and self.recording_storage_secret_key.get_secret_value()
        )

    @property
    def email_configured(self) -> bool:
        return bool(self.smtp_host and self.email_from)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
