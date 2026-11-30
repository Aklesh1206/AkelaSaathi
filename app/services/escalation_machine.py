"""Upgrade 5: Zero-Touch Distress Escalation State Machine (Confirm -> Escalate -> 112)."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone

from app.config import AppConfig
from app.ml.keyword_spotter import spot_distress_keyword
from app.services.tts_service import to_hindi_speech_script
from app.utils.fuzzy import normalize_text


def _log_event(db: sqlite3.Connection, parent_id: str, evt_type: str, payload: dict) -> None:
    db.execute(
        "INSERT INTO events (event_id, parent_id, type, payload_json, ts, shareable) VALUES (?, ?, ?, ?, ?, 1)",
        (f"evt_{uuid.uuid4().hex[:8]}", parent_id, evt_type, json.dumps(payload), datetime.now(timezone.utc).isoformat()),
    )


def trigger_distress_confirmation(db: sqlite3.Connection, parent_id: str, keyword: str, score: float) -> dict[str, object]:
    esc_id = f"esc_{uuid.uuid4().hex[:8]}"
    now = datetime.now(timezone.utc).isoformat()
    state_log = [{"state": "CONFIRM_ASKED", "keyword": keyword, "score": score, "ts": now}]

    db.execute(
        """
        INSERT INTO escalations (esc_id, parent_id, trigger_keyword, score, state, state_log_json, outcome, ts)
        VALUES (?, ?, ?, ?, 'CONFIRM_ASKED', ?, 'awaiting_confirmation', ?)
        """,
        (esc_id, parent_id, keyword, score, json.dumps(state_log), now),
    )
    _log_event(db, parent_id, "distress_trigger", {"esc_id": esc_id, "keyword": keyword, "score": score})
    _log_event(db, parent_id, "escalation_step", {"esc_id": esc_id, "level": "CONFIRM_ASKED", "result": "waiting_8s"})
    db.commit()

    return {
        "escId": esc_id,
        "state": "CONFIRM_ASKED",
        "keyword": keyword,
        "score": score,
        "timeoutSeconds": 8,
        "spokenPrompt": "Kya aap theek hain? Haan ya na bolo.",
        "speechText": to_hindi_speech_script("Kya aap theek hain? Haan ya na bolo."),
    }


def advance_escalation(db: sqlite3.Connection, esc_id: str, signal: str, config: AppConfig) -> dict[str, object]:
    esc = db.execute("SELECT * FROM escalations WHERE esc_id = ?", (esc_id,)).fetchone()
    if not esc:
        raise ValueError(f"Escalation {esc_id} not found")

    now = datetime.now(timezone.utc).isoformat()
    state_log = json.loads(esc["state_log_json"] or "[]")
    norm = normalize_text(signal)

    child = db.execute(
        "SELECT name, phone FROM family_members WHERE parent_id = ? AND role = 'child' ORDER BY priority ASC LIMIT 1",
        (esc["parent_id"],),
    ).fetchone()
    backup = db.execute(
        "SELECT name, phone FROM family_members WHERE parent_id = ? AND role = 'backup' ORDER BY priority ASC LIMIT 1",
        (esc["parent_id"],),
    ).fetchone()

    next_state = esc["state"]
    outcome = esc["outcome"]
    spoken_prompt = ""
    notifications = []

    is_yes = norm in ("haan", "yes", "theek hoon", "ok")
    is_no_or_repeat = norm in ("na", "nahi", "no", "timeout", "silence") or bool(spot_distress_keyword(norm)["hit"])

    if esc["state"] == "CONFIRM_ASKED" and is_yes:
        next_state = "CANCELLED"
        outcome = "false_alarm_cancelled_by_parent"
        spoken_prompt = "Achha, sunke tassalli hui. Main yahin hoon, aaram se baithiye."
    elif esc["state"] == "CONFIRM_ASKED" and not is_no_or_repeat:
        next_state = "CONFIRM_ASKED_2"
        outcome = "reasking_confirmation"
        spoken_prompt = "Mujhe saaf sunai nahi diya. Kya aap theek hain? Sirf haan ya na boliye."
    elif esc["state"] in ("CONFIRM_ASKED", "CONFIRM_ASKED_2") and (is_no_or_repeat or esc["state"] == "CONFIRM_ASKED_2"):
        if esc["state"] == "CONFIRM_ASKED_2" and is_yes:
            next_state = "CANCELLED"
            outcome = "cancelled_on_second_check"
            spoken_prompt = "Theek hai, dhanyavaad. Chinta ki baat nahi hai."
        else:
            next_state = "ESCALATE_L1"
            outcome = "family_alerted_dial_112_instructed"
            child_label = f"{child['name']} ({child['phone']})" if child else "family member"
            notifications.append(
                {
                    "target": child_label,
                    "channel": "whatsapp_voice_note_and_call" if config.whatsapp.configured else "simulated_whatsapp_and_call_key_not_set",
                    "message": f"Urgent alert: Parent triggered '{esc['trigger_keyword']}'. Confirmation failed/unanswered.",
                }
            )
            child_name = child["name"] if child else "aapke bete/beti"
            spoken_prompt = (
                f"Main abhi {child_name} ko alert aur call bhej raha hoon. "
                "Agar turant madad chahiye toh kripya 112 par phone kijiye."
            )
    elif esc["state"] == "ESCALATE_L1" and (norm in ("child unanswered", "escalate backup") or signal in ("child_unanswered", "escalate_backup")):
        next_state = "ESCALATE_L2"
        outcome = "backup_contact_called_dial_112_instructed"
        backup_label = f"{backup['name']} ({backup['phone']})" if backup else "backup contact"
        notifications.append(
            {
                "target": backup_label,
                "channel": "twilio_pstn_call" if config.twilio.configured else "simulated_backup_call_key_not_set",
                "message": f"Backup escalation: Child did not answer within window for '{esc['trigger_keyword']}'.",
            }
        )
        child_name = child["name"] if child else "Beta"
        backup_name = backup["name"] if backup else "backup contact"
        spoken_prompt = (
            f"{child_name} ne phone nahi uthaya, isliye main ab {backup_name} ko phone laga raha hoon. "
            "Kripya zaroorat ho toh 112 par phone kijiye."
        )

    state_log.append({"state": next_state, "signal": signal, "ts": now, "notifications": notifications})
    db.execute(
        "UPDATE escalations SET state = ?, state_log_json = ?, outcome = ? WHERE esc_id = ?",
        (next_state, json.dumps(state_log), outcome, esc_id),
    )
    _log_event(db, esc["parent_id"], "escalation_step", {"esc_id": esc_id, "level": next_state, "signal": signal, "outcome": outcome})
    db.commit()

    return {
        "escId": esc_id,
        "state": next_state,
        "outcome": outcome,
        "spokenPrompt": spoken_prompt,
        "speechText": to_hindi_speech_script(spoken_prompt),
        "notifications": notifications,
        "dial112InstructionIncluded": next_state.startswith("ESCALATE"),
        "stateLog": state_log,
    }
