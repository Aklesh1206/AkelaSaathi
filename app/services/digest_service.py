"""Upgrade 4: Automated Evening WhatsApp Family Digest (Events-Only + Privacy Filter)."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone

from app.config import AppConfig
from app.db.database import resolve_parent_addressing
from app.services.drift_service import recompute_parent_drift
from app.utils.guardrails import apply_digest_privacy_filter, enforce_non_clinical_output


def build_evening_digest(db: sqlite3.Connection, parent_id: str, config: AppConfig) -> dict[str, object]:
    parent = db.execute("SELECT * FROM parents WHERE parent_id = ?", (parent_id,)).fetchone()
    child = db.execute(
        "SELECT * FROM family_members WHERE parent_id = ? AND role = 'child' ORDER BY priority ASC LIMIT 1",
        (parent_id,),
    ).fetchone()
    consent = db.execute(
        "SELECT granted FROM consents WHERE parent_id = ? AND scope = 'digest' ORDER BY granted_at DESC LIMIT 1",
        (parent_id,),
    ).fetchone()

    if consent and not consent["granted"]:
        return {
            "stopped": True,
            "reason": "Parent withdrew digest consent (G6).",
            "channel": "none",
            "whatsappStatus": config.whatsapp.status_message,
            "text": "Digest paused: parent has turned off daily family sharing.",
            "privacyFilterLog": [],
            "sourceEventCount": 0,
        }

    today_prefix = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    events = [
        dict(r)
        for r in db.execute(
            "SELECT * FROM events WHERE parent_id = ? AND substr(ts, 1, 10) = ? ORDER BY ts ASC",
            (parent_id, today_prefix),
        ).fetchall()
    ]
    schedule = db.execute("SELECT * FROM medicine_schedule WHERE parent_id = ? AND active = 1", (parent_id,)).fetchall()

    taken_ids = set()
    requests = []
    held_back_refs = []
    completed_calls = 0
    missed_calls = 0

    for evt in events:
        payload = json.loads(evt["payload_json"] or "{}")
        if evt["type"] == "medicine_confirmed" and payload.get("item_id"):
            taken_ids.add(payload["item_id"])
        elif evt["type"] == "call_completed":
            completed_calls += 1
        elif evt["type"] == "call_missed":
            missed_calls += 1
        elif evt["type"] == "parent_request" and evt["shareable"] == 1 and payload.get("label"):
            requests.append(str(payload["label"]))
        elif evt["type"] == "hold_back" or evt["shareable"] == 0:
            ref = payload.get("item_ref") or payload.get("label") or ""
            if ref:
                held_back_refs.append(str(ref))

    drift = recompute_parent_drift(db, parent_id)
    if drift["driftFlagged"]:
        mood_line = "Aaj awaaz thodi shaant lagi — pyaar se ek call kar lena accha rahega."
    elif completed_calls > 0:
        mood_line = "Baat-cheet aam dino ki tarah warm aur normal rahi."
    elif missed_calls > 0:
        mood_line = "Aaj koi call nahi hui (phone unanswered / off)."
    else:
        mood_line = "Aaj abhi tak koi call poori nahi hui."

    child_name = child["name"] if child else "Beta"
    _, parent_name = resolve_parent_addressing(parent)

    candidate_lines = [
        f"Namaste {child_name} 🙏",
        f"Aaj {parent_name} ne {len(taken_ids)}/{len(schedule)} dawaiyaan confirm ki.",
        f"Mood note: {mood_line}",
    ]
    for req in requests:
        candidate_lines.append(f"Parent note: {req}")
    for hold in held_back_refs:
        candidate_lines.append(f"Withheld item check: {hold}")

    candidate_lines.append(f'Aaj raat baat karne ke liye: "{drift["trendCard"]["opener"]}"')
    candidate_lines.append('Reply "call now" to connect, or "stop" to pause.')

    kept, removed = apply_digest_privacy_filter(candidate_lines, held_back_refs)
    digest_text, _ = enforce_non_clinical_output("\n".join(kept))

    channel = (
        "whatsapp_template"
        if config.whatsapp.configured
        else ("sms_fallback" if config.twilio.configured else "local_preview_sms_fallback")
    )
    delivery_status = "sent_via_whatsapp_cloud_api" if config.whatsapp.configured else "key_not_set_simulated_preview"

    digest_id = f"dig_{uuid.uuid4().hex[:8]}"
    db.execute(
        "INSERT INTO digests (digest_id, parent_id, date, text, channel, delivery_status) VALUES (?, ?, ?, ?, ?, ?)",
        (digest_id, parent_id, today_prefix, digest_text, channel, delivery_status),
    )
    db.commit()

    return {
        "digestId": digest_id,
        "stopped": False,
        "channel": channel,
        "deliveryStatus": delivery_status,
        "whatsappStatus": config.whatsapp.status_message,
        "twilioStatus": config.twilio.status_message,
        "text": digest_text,
        "heldBackCount": len(held_back_refs),
        "privacyFilterLog": removed,
        "sourceEventCount": len(events),
    }


def handle_family_reply(db: sqlite3.Connection, parent_id: str, raw_reply: str, config: AppConfig) -> dict[str, object]:
    lower = str(raw_reply or "").strip().lower()
    intent = "unsupported"
    if any(k in lower for k in ("call now", "abhi call", "connect", "phone lagao")):
        intent = "call_now"
    elif any(k in lower for k in ("stop", "band karo", "pause", "unsubscribe")):
        intent = "stop_digest"
    elif any(k in lower for k in ("ok", "okay", "thanks", "thank you", "shukriya", "theek", "haan", "ji")):
        intent = "acknowledge"

    now = datetime.now(timezone.utc).isoformat()
    if intent == "call_now":
        msg = (
            "Placing Twilio call bridge between family member and parent now."
            if config.twilio.configured
            else "Key not set (Twilio) — simulated call trigger queued to connect family & parent."
        )
        db.execute(
            "INSERT INTO events (event_id, parent_id, type, payload_json, ts, shareable) VALUES (?, ?, 'family_call_requested', ?, ?, 1)",
            (f"evt_{uuid.uuid4().hex[:8]}", parent_id, json.dumps({"trigger": "reply_call_now"}), now),
        )
        db.commit()
    elif intent == "stop_digest":
        db.execute(
            "INSERT INTO consents (consent_id, parent_id, scope, granted, granted_at, withdrawn_at, script_version) VALUES (?, ?, 'digest', 0, ?, ?, 'family-reply')",
            (f"con_{uuid.uuid4().hex[:8]}", parent_id, now, now),
        )
        db.commit()
        msg = "Evening digest paused immediately."
    elif intent == "acknowledge":
        msg = "Acknowledgement logged. Thank you!"
    else:
        msg = 'Main sirf "call now" ya "stop" samajh sakta hoon. Kripya inmein se ek bhejein.'

    return {"reply": raw_reply, "intent": intent, "actionMessage": msg}
