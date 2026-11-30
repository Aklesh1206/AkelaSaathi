"""Configuration loader with zero-key startup guarantee."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

# Load .env only if it exists; never fail when absent.
_ENV_PATH = Path.cwd() / ".env"
if _ENV_PATH.exists():
    load_dotenv(_ENV_PATH, override=False)

_PLACEHOLDER_MARKERS = ("your_", "placeholder", "changeme", "example")


def _is_configured(value: str | None) -> bool:
    if not value:
        return False
    cleaned = value.strip()
    if not cleaned:
        return False
    lower = cleaned.lower()
    return not any(marker in lower for marker in _PLACEHOLDER_MARKERS)


@dataclass(frozen=True)
class IntegrationStatus:
    configured: bool
    status_message: str
    secret: str | None = None
    extra: str | None = None

    def to_public_dict(self) -> dict:
        return {
            "configured": self.configured,
            "statusMessage": self.status_message,
        }


@dataclass(frozen=True)
class AppConfig:
    port: int
    host: str
    db_path: str
    timezone: str
    digest_hour_local: int
    public_base_url: str
    require_auth: bool
    sarvam: IntegrationStatus
    groq: IntegrationStatus
    gemini: IntegrationStatus
    twilio: IntegrationStatus
    whatsapp: IntegrationStatus

    def integrations_dict(self) -> dict:
        return {
            "sarvam": self.sarvam.to_public_dict(),
            "groq": self.groq.to_public_dict(),
            "gemini": self.gemini.to_public_dict(),
            "twilio": self.twilio.to_public_dict(),
            "whatsapp": self.whatsapp.to_public_dict(),
        }


def get_config() -> AppConfig:
    port = int(os.environ.get("PORT", "3000") or "3000")
    host = os.environ.get("HOST", "0.0.0.0") or "0.0.0.0"
    db_path = os.environ.get("DB_PATH") or str(Path.cwd() / "data" / "akelasaathi.db")
    timezone = os.environ.get("DEFAULT_TIMEZONE", "Asia/Kolkata")
    digest_hour = int(os.environ.get("DIGEST_HOUR_LOCAL", "20") or "20")
    public_base_url = os.environ.get("PUBLIC_BASE_URL") or f"http://localhost:{port}"
    require_auth = os.environ.get("REQUIRE_AUTH", "false").strip().lower() in ("1", "true", "yes")

    sarvam_key = os.environ.get("SARVAM_API_KEY", "")
    groq_key = os.environ.get("GROQ_API_KEY", "")
    gemini_key = os.environ.get("GEMINI_API_KEY", "")
    twilio_sid = os.environ.get("TWILIO_ACCOUNT_SID", "")
    twilio_tok = os.environ.get("TWILIO_AUTH_TOKEN", "")
    twilio_phone = os.environ.get("TWILIO_PHONE_NUMBER", "")
    wa_token = os.environ.get("WHATSAPP_TOKEN", "")
    wa_phone_id = os.environ.get("WHATSAPP_PHONE_ID", "")

    sarvam_ok = _is_configured(sarvam_key)
    groq_ok = _is_configured(groq_key)
    gemini_ok = _is_configured(gemini_key)
    twilio_ok = _is_configured(twilio_sid) and _is_configured(twilio_tok)
    wa_ok = _is_configured(wa_token) and _is_configured(wa_phone_id)

    return AppConfig(
        port=port,
        host=host,
        db_path=db_path,
        timezone=timezone,
        digest_hour_local=digest_hour,
        public_base_url=public_base_url,
        require_auth=require_auth,
        sarvam=IntegrationStatus(
            configured=sarvam_ok,
            secret=sarvam_key.strip() if sarvam_ok else None,
            status_message=(
                "Connected (Sarvam Saaras v4 / Bulbul v4 / 105B)"
                if sarvam_ok
                else "Key not set — using stateful Hinglish engine & Edge neural TTS"
            ),
        ),
        groq=IntegrationStatus(
            configured=groq_ok,
            secret=groq_key.strip() if groq_ok else None,
            status_message=(
                "Connected (Groq Llama-3.3-70B Live)"
                if groq_ok
                else "Key not set — optional fast live Hinglish chat"
            ),
        ),
        gemini=IntegrationStatus(
            configured=gemini_ok,
            secret=gemini_key.strip() if gemini_ok else None,
            status_message=(
                "Connected (Gemini 2.5 Flash Live)"
                if gemini_ok
                else "Key not set — optional Google Gemini Hinglish chat"
            ),
        ),
        twilio=IntegrationStatus(
            configured=twilio_ok,
            secret=twilio_sid.strip() if twilio_ok else None,
            extra=twilio_phone.strip() if twilio_phone else None,
            status_message=(
                "Connected (Twilio PSTN & SMS)"
                if twilio_ok
                else "Key not set — using simulated call & SMS fallback log"
            ),
        ),
        whatsapp=IntegrationStatus(
            configured=wa_ok,
            secret=wa_token.strip() if wa_ok else None,
            extra=wa_phone_id.strip() if wa_phone_id else None,
            status_message=(
                "Connected (Meta WhatsApp Cloud API)"
                if wa_ok
                else "Key not set — previewing template digest + SMS fallback log"
            ),
        ),
    )
