"""Runtime Integration Key overrides (Sarvam, Twilio, WhatsApp) & Platform API Keys (X-API-Key)."""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
import uuid
from dataclasses import replace
from datetime import datetime, timezone

from app.config import AppConfig, IntegrationStatus, _is_configured

MANAGED_KEY_NAMES = (
    "SARVAM_API_KEY",
    "GROQ_API_KEY",
    "GEMINI_API_KEY",
    "TWILIO_ACCOUNT_SID",
    "TWILIO_AUTH_TOKEN",
    "TWILIO_PHONE_NUMBER",
    "WHATSAPP_TOKEN",
    "WHATSAPP_PHONE_ID",
    "WHATSAPP_VERIFY_TOKEN",
)


def _mask_secret(value: str | None) -> str:
    if not value:
        return ""
    s = value.strip()
    if len(s) <= 6:
        return "*" * len(s)
    return f"{s[:4]}...{s[-4:]}"


def get_effective_config(db: sqlite3.Connection, base_config: AppConfig) -> AppConfig:
    """Merges SQLite app_settings overrides on top of base environment config."""
    rows = {
        r["setting_key"]: r["setting_value"]
        for r in db.execute("SELECT setting_key, setting_value FROM app_settings").fetchall()
    }

    def resolve(env_val: str | None, key_name: str) -> str:
        if key_name in rows and rows[key_name] != "":
            return rows[key_name]
        return env_val or ""

    sarvam_key = resolve(base_config.sarvam.secret, "SARVAM_API_KEY")
    groq_key = resolve(base_config.groq.secret, "GROQ_API_KEY")
    gemini_key = resolve(base_config.gemini.secret, "GEMINI_API_KEY")
    twilio_sid = resolve(base_config.twilio.secret, "TWILIO_ACCOUNT_SID")
    twilio_tok = rows.get("TWILIO_AUTH_TOKEN", "")
    if not twilio_tok and base_config.twilio.configured:
        twilio_tok = "env_configured"
    twilio_phone = resolve(base_config.twilio.extra, "TWILIO_PHONE_NUMBER")
    wa_token = resolve(base_config.whatsapp.secret, "WHATSAPP_TOKEN")
    wa_phone_id = resolve(base_config.whatsapp.extra, "WHATSAPP_PHONE_ID")

    sarvam_ok = _is_configured(sarvam_key)
    groq_ok = _is_configured(groq_key)
    gemini_ok = _is_configured(gemini_key)
    twilio_ok = _is_configured(twilio_sid) and _is_configured(twilio_tok)
    wa_ok = _is_configured(wa_token) and _is_configured(wa_phone_id)

    return replace(
        base_config,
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


def get_masked_service_keys(db: sqlite3.Connection, base_config: AppConfig) -> dict[str, object]:
    effective = get_effective_config(db, base_config)
    rows = {
        r["setting_key"]: r["setting_value"]
        for r in db.execute("SELECT setting_key, setting_value FROM app_settings").fetchall()
    }
    fields = {}
    for k in MANAGED_KEY_NAMES:
        val = rows.get(k, "")
        fields[k] = {
            "configured": _is_configured(val),
            "masked": _mask_secret(val) if _is_configured(val) else "",
            "source": "ui_settings" if _is_configured(val) else "not_set",
        }
    return {
        "integrations": effective.integrations_dict(),
        "keys": fields,
    }


def save_service_keys(db: sqlite3.Connection, updates: dict[str, str | None], base_config: AppConfig) -> dict[str, object]:
    now = datetime.now(timezone.utc).isoformat()
    for key_name in MANAGED_KEY_NAMES:
        if key_name not in updates:
            continue
        val = str(updates[key_name] or "").strip()
        if not val:
            db.execute("DELETE FROM app_settings WHERE setting_key = ?", (key_name,))
        else:
            db.execute(
                """
                INSERT INTO app_settings (setting_key, setting_value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(setting_key) DO UPDATE SET setting_value = excluded.setting_value, updated_at = excluded.updated_at
                """,
                (key_name, val, now),
            )
    db.commit()
    return get_masked_service_keys(db, base_config)


# --- AkelaSaathi Platform API Keys (X-API-Key: ak_live_...) ---

def _hash_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_api_key(db: sqlite3.Connection, name: str, scopes: str = "read,write") -> dict[str, object]:
    raw_key = f"ak_live_{secrets.token_urlsafe(24)}"
    key_id = f"key_{uuid.uuid4().hex[:8]}"
    prefix = raw_key[:14] + "..."
    now = datetime.now(timezone.utc).isoformat()
    db.execute(
        "INSERT INTO api_keys (key_id, name, key_prefix, key_hash, scopes, created_at, revoked) VALUES (?, ?, ?, ?, ?, ?, 0)",
        (key_id, name.strip(), prefix, _hash_key(raw_key), scopes, now),
    )
    db.commit()
    return {
        "keyId": key_id,
        "name": name.strip(),
        "keyPrefix": prefix,
        "apiKey": raw_key,  # Returned once on creation
        "scopes": scopes,
        "createdAt": now,
    }


def list_api_keys(db: sqlite3.Connection) -> list[dict[str, object]]:
    rows = db.execute(
        "SELECT key_id, name, key_prefix, scopes, created_at, last_used_at, revoked FROM api_keys WHERE revoked = 0 ORDER BY created_at DESC"
    ).fetchall()
    return [
        {
            "keyId": r["key_id"],
            "name": r["name"],
            "keyPrefix": r["key_prefix"],
            "scopes": r["scopes"],
            "createdAt": r["created_at"],
            "lastUsedAt": r["last_used_at"],
        }
        for r in rows
    ]


def revoke_api_key(db: sqlite3.Connection, key_id: str) -> bool:
    cur = db.execute("UPDATE api_keys SET revoked = 1 WHERE key_id = ?", (key_id,))
    db.commit()
    return cur.rowcount > 0


def verify_api_key(db: sqlite3.Connection, raw_key: str | None) -> dict[str, object] | None:
    if not raw_key or not raw_key.startswith("ak_live_"):
        return None
    row = db.execute(
        "SELECT key_id, name, scopes FROM api_keys WHERE key_hash = ? AND revoked = 0",
        (_hash_key(raw_key.strip()),),
    ).fetchone()
    if not row:
        return None
    now = datetime.now(timezone.utc).isoformat()
    db.execute("UPDATE api_keys SET last_used_at = ? WHERE key_id = ?", (now, row["key_id"]))
    db.commit()
    return {"keyId": row["key_id"], "name": row["name"], "scopes": row["scopes"]}
