"""SQLite database schema (Section 8.1) and realistic demo seeding."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

SEED_DRUG_LEXICON = [
    ("lex_001", "Stamlo 5", "Amlodipine", "", "Dr. Reddys", "tablet", "amlodipine"),
    ("lex_002", "Amlopress 5", "Amlodipine", "", "Cipla", "tablet", "amlodipine"),
    ("lex_003", "Amlokind 5", "Amlodipine", "", "Mankind", "tablet", "amlodipine"),
    ("lex_004", "Amiodarone 100", "Amiodarone", "", "Sanofi", "tablet", "amiodarone"),
    ("lex_005", "Amlodipine 5", "Amlodipine", "", "Generic", "tablet", "amlodipine"),
    ("lex_006", "Glycomet 500", "Metformin", "", "USV", "tablet", "metformin"),
    ("lex_007", "Glycomet SR 500", "Metformin", "", "USV", "tablet", "metformin"),
    ("lex_008", "Telma 40", "Telmisartan", "", "Glenmark", "tablet", "telmisartan"),
    ("lex_009", "Telmikind 40", "Telmisartan", "", "Mankind", "tablet", "telmisartan"),
    ("lex_010", "Atorva 10", "Atorvastatin", "", "Zydus", "tablet", "atorvastatin"),
    ("lex_011", "Tonact 10", "Atorvastatin", "", "Lupin", "tablet", "atorvastatin"),
    ("lex_012", "Ecosprin 75", "Aspirin", "", "USV", "tablet", "aspirin"),
    ("lex_013", "Clopitab 75", "Clopidogrel", "", "Lupin", "tablet", "clopidogrel"),
    ("lex_014", "Pan 40", "Pantoprazole", "", "Alkem", "tablet", "pantoprazole"),
    ("lex_015", "Thyronorm 50", "Levothyroxine", "", "Abbott", "tablet", "levothyroxine"),
    ("lex_016", "Losar 50", "Losartan", "", "Unichem", "tablet", "losartan"),
    ("lex_017", "Amaryl 1", "Glimepiride", "", "Sanofi", "tablet", "glimepiride"),
    ("lex_018", "Dolo 650", "Paracetamol", "", "Micro Labs", "tablet", "paracetamol"),
    ("lex_019", "Azithral 500", "Azithromycin", "", "Alembic", "tablet", "azithromycin"),
    ("lex_020", "Azathioprine 50", "Azathioprine", "", "RPG", "tablet", "azathioprine"),
]


def init_database(db_path: str) -> sqlite3.Connection:
    if db_path != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA foreign_keys = ON;")

    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS parents (
            parent_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            city TEXT NOT NULL DEFAULT 'Lucknow',
            phone TEXT NOT NULL,
            language TEXT NOT NULL DEFAULT 'hinglish',
            gender TEXT NOT NULL DEFAULT 'female',
            salutation TEXT NOT NULL DEFAULT 'Maa',
            preferred_override_slot TEXT,
            created_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active'
        );

        CREATE TABLE IF NOT EXISTS family_members (
            family_id TEXT PRIMARY KEY,
            parent_id TEXT NOT NULL,
            name TEXT NOT NULL,
            phone TEXT NOT NULL,
            whatsapp_opt_in INTEGER NOT NULL DEFAULT 1,
            language TEXT NOT NULL DEFAULT 'hinglish',
            role TEXT NOT NULL,
            priority INTEGER NOT NULL DEFAULT 1,
            FOREIGN KEY (parent_id) REFERENCES parents(parent_id)
        );

        CREATE TABLE IF NOT EXISTS consents (
            consent_id TEXT PRIMARY KEY,
            parent_id TEXT NOT NULL,
            scope TEXT NOT NULL,
            granted INTEGER NOT NULL,
            granted_at TEXT NOT NULL,
            withdrawn_at TEXT,
            script_version TEXT NOT NULL DEFAULT 'v1.0-hinglish',
            FOREIGN KEY (parent_id) REFERENCES parents(parent_id)
        );

        CREATE TABLE IF NOT EXISTS medicine_schedule (
            item_id TEXT PRIMARY KEY,
            parent_id TEXT NOT NULL,
            drug_name TEXT NOT NULL,
            strength_value REAL NOT NULL,
            strength_unit TEXT NOT NULL,
            time_of_day TEXT NOT NULL,
            active INTEGER NOT NULL DEFAULT 1,
            FOREIGN KEY (parent_id) REFERENCES parents(parent_id)
        );

        CREATE TABLE IF NOT EXISTS drug_lexicon (
            drug_id TEXT PRIMARY KEY,
            brand_name TEXT NOT NULL,
            composition_1 TEXT NOT NULL,
            composition_2 TEXT DEFAULT '',
            manufacturer TEXT DEFAULT '',
            type TEXT DEFAULT 'tablet',
            norm_name TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS calls (
            call_id TEXT PRIMARY KEY,
            parent_id TEXT NOT NULL,
            slot TEXT NOT NULL,
            placed_at TEXT NOT NULL,
            answered INTEGER NOT NULL,
            duration_s INTEGER NOT NULL,
            voiced_s INTEGER NOT NULL,
            quality_ok INTEGER NOT NULL,
            reward REAL NOT NULL,
            is_exploration INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (parent_id) REFERENCES parents(parent_id)
        );

        CREATE TABLE IF NOT EXISTS call_features (
            call_id TEXT PRIMARY KEY,
            parent_id TEXT NOT NULL,
            date TEXT NOT NULL,
            f0_mean REAL NOT NULL,
            f0_sd REAL NOT NULL,
            jitter REAL NOT NULL,
            shimmer REAL NOT NULL,
            hnr REAL NOT NULL,
            pause_ratio REAL NOT NULL,
            speech_rate REAL NOT NULL,
            pos_word_ratio REAL NOT NULL,
            neg_word_ratio REAL NOT NULL,
            minimal_reply_ratio REAL NOT NULL,
            arousal_score REAL NOT NULL DEFAULT 0.5,
            valence_score REAL NOT NULL DEFAULT 0.5,
            quality_ok INTEGER NOT NULL,
            FOREIGN KEY (parent_id) REFERENCES parents(parent_id)
        );

        CREATE TABLE IF NOT EXISTS baselines (
            parent_id TEXT NOT NULL,
            feature TEXT NOT NULL,
            mean REAL NOT NULL,
            std REAL NOT NULL,
            n_calls INTEGER NOT NULL,
            frozen INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (parent_id, feature)
        );

        CREATE TABLE IF NOT EXISTS drift_scores (
            parent_id TEXT NOT NULL,
            date TEXT NOT NULL,
            feature_group TEXT NOT NULL,
            z REAL NOT NULL,
            cusum REAL NOT NULL,
            rolling7 REAL NOT NULL,
            flag INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (parent_id, date, feature_group)
        );

        CREATE TABLE IF NOT EXISTS bandit_state (
            parent_id TEXT NOT NULL,
            arm TEXT NOT NULL,
            A_json TEXT NOT NULL,
            b_json TEXT NOT NULL,
            n INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (parent_id, arm)
        );

        CREATE TABLE IF NOT EXISTS slot_blocks (
            parent_id TEXT NOT NULL,
            arm TEXT NOT NULL,
            reason TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (parent_id, arm)
        );

        CREATE TABLE IF NOT EXISTS strip_checks (
            check_id TEXT PRIMARY KEY,
            parent_id TEXT NOT NULL,
            ocr_name TEXT NOT NULL,
            ocr_strength TEXT NOT NULL,
            ocr_expiry TEXT NOT NULL,
            match_item_id TEXT,
            result TEXT NOT NULL,
            retakes INTEGER NOT NULL DEFAULT 0,
            spoken_message TEXT NOT NULL,
            ts TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS events (
            event_id TEXT PRIMARY KEY,
            parent_id TEXT NOT NULL,
            type TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            ts TEXT NOT NULL,
            shareable INTEGER NOT NULL DEFAULT 1
        );

        CREATE TABLE IF NOT EXISTS digests (
            digest_id TEXT PRIMARY KEY,
            parent_id TEXT NOT NULL,
            date TEXT NOT NULL,
            text TEXT NOT NULL,
            channel TEXT NOT NULL,
            delivery_status TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS escalations (
            esc_id TEXT PRIMARY KEY,
            parent_id TEXT NOT NULL,
            trigger_keyword TEXT NOT NULL,
            score REAL NOT NULL,
            state TEXT NOT NULL,
            state_log_json TEXT NOT NULL,
            outcome TEXT NOT NULL,
            ts TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS biometric_credentials (
            credential_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            display_name TEXT NOT NULL,
            attestation_obj_b64 TEXT NOT NULL,
            transports_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS face_profiles (
            profile_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            display_name TEXT NOT NULL,
            embedding_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS auth_challenges (
            challenge TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            expires_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS auth_sessions (
            token TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            display_name TEXT NOT NULL,
            method TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS app_settings (
            setting_key TEXT PRIMARY KEY,
            setting_value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS api_keys (
            key_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            key_prefix TEXT NOT NULL,
            key_hash TEXT NOT NULL,
            scopes TEXT NOT NULL DEFAULT 'read,write',
            created_at TEXT NOT NULL,
            last_used_at TEXT,
            revoked INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS conversation_turns (
            turn_id TEXT PRIMARY KEY,
            parent_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            topic TEXT NOT NULL DEFAULT '',
            ts TEXT NOT NULL,
            FOREIGN KEY (parent_id) REFERENCES parents(parent_id)
        );
        """
    )
    _migrate_schema(conn)
    seed_demo_data(conn)
    return conn


def _migrate_schema(conn: sqlite3.Connection) -> None:
    """Safely adds columns if an older prototype SQLite file is present."""
    migrations = [
        ("parents", "gender", "TEXT NOT NULL DEFAULT 'female'"),
        ("parents", "salutation", "TEXT NOT NULL DEFAULT 'Maa'"),
        ("call_features", "arousal_score", "REAL NOT NULL DEFAULT 0.5"),
        ("call_features", "valence_score", "REAL NOT NULL DEFAULT 0.5"),
        ("calls", "is_exploration", "INTEGER NOT NULL DEFAULT 0"),
        ("strip_checks", "spoken_message", "TEXT NOT NULL DEFAULT ''"),
        ("escalations", "state", "TEXT NOT NULL DEFAULT 'IDLE'"),
    ]
    for table, col, ddl in migrations:
        cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if cols and col not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
    conn.commit()


def resolve_parent_addressing(parent: sqlite3.Row | dict | None) -> tuple[str, str]:
    """Return normalized (gender, salutation) for respectful Hindi addressing."""
    if not parent:
        return "female", "Maa"
    data = dict(parent)
    raw_gender = str(data.get("gender") or "").strip().lower()
    raw_sal = str(data.get("salutation") or "").strip()
    if raw_gender not in ("female", "male"):
        name_lower = str(data.get("name") or "").lower()
        raw_gender = (
            "male"
            if any(tok in name_lower for tok in ("papa", "babaji", "dadaji", "nanaji", "pitaji", "bauji"))
            else "female"
        )
    if not raw_sal:
        raw_sal = "Papa" if raw_gender == "male" else "Maa"
    return raw_gender, raw_sal


def _days_ago_iso(days_ago: int, hour: int = 18) -> str:
    dt = datetime.now(timezone.utc) - timedelta(days=days_ago)
    dt = dt.replace(hour=max(0, hour - 5), minute=30, second=0, microsecond=0)
    return dt.isoformat()


def _date_days_ago(days_ago: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).strftime("%Y-%m-%d")


def reset_and_reseed_database(conn: sqlite3.Connection) -> None:
    tables = (
        "conversation_turns",
        "escalations",
        "digests",
        "events",
        "strip_checks",
        "slot_blocks",
        "bandit_state",
        "drift_scores",
        "baselines",
        "call_features",
        "calls",
        "medicine_schedule",
        "consents",
        "family_members",
        "parents",
        "drug_lexicon",
    )
    for table in tables:
        conn.execute(f"DELETE FROM {table};")
    conn.commit()
    seed_demo_data(conn)


def seed_demo_data(conn: sqlite3.Connection) -> None:
    count = conn.execute("SELECT COUNT(*) FROM parents").fetchone()[0]
    if count > 0:
        return

    conn.executemany(
        """
        INSERT INTO drug_lexicon (drug_id, brand_name, composition_1, composition_2, manufacturer, type, norm_name)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        SEED_DRUG_LEXICON,
    )

    parent_id = "parent_maa_01"
    conn.execute(
        """
        INSERT INTO parents (parent_id, name, city, phone, language, gender, salutation, preferred_override_slot, created_at, status)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (parent_id, "Kamla Devi (Maa)", "Lucknow", "+919800001122", "hinglish", "female", "Maa", None, _days_ago_iso(20), "active"),
    )

    conn.executemany(
        """
        INSERT INTO family_members (family_id, parent_id, name, phone, whatsapp_opt_in, language, role, priority)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ("fam_child_01", parent_id, "Rohan", "+919811112233", 1, "hinglish", "child", 1),
            ("fam_backup_01", parent_id, "Meena Mausi (Neighbour)", "+919822223344", 1, "hinglish", "backup", 2),
        ],
    )

    conn.executemany(
        """
        INSERT INTO consents (consent_id, parent_id, scope, granted, granted_at, withdrawn_at, script_version)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ("con_1", parent_id, "call_features", 1, _days_ago_iso(20), None, "v1.0-hinglish"),
            ("con_2", parent_id, "digest", 1, _days_ago_iso(20), None, "v1.0-hinglish"),
            ("con_3", parent_id, "keyword_listening", 1, _days_ago_iso(20), None, "v1.0-hinglish"),
        ],
    )

    conn.executemany(
        """
        INSERT INTO medicine_schedule (item_id, parent_id, drug_name, strength_value, strength_unit, time_of_day, active)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ("med_01", parent_id, "Amlodipine", 5, "mg", "08:00 AM (Fixed)", 1),
            ("med_02", parent_id, "Metformin", 500, "mg", "01:30 PM (Fixed)", 1),
            ("med_03", parent_id, "Atorvastatin", 10, "mg", "09:00 PM (Fixed)", 1),
        ],
    )

    slots = [
        "evening", "evening", "morning", "evening", "afternoon",
        "evening", "evening", "morning", "evening", "evening",
        "evening", "evening", "afternoon", "evening", "evening",
    ]

    for i in range(15):
        days_ago = 15 - i
        call_id = f"call_seed_{i + 1:02d}"
        is_baseline = i < 10
        slot = slots[i]
        noise = ((i % 3) - 1) * 0.04

        duration = 145 + (i % 4) * 18 if is_baseline else 78 + (i % 2) * 12
        voiced = round(duration * 0.62)
        reward = 1.0 if duration >= 60 else 0.3
        hour = 10 if slot == "morning" else 15 if slot == "afternoon" else 18

        conn.execute(
            """
            INSERT INTO calls (call_id, parent_id, slot, placed_at, answered, duration_s, voiced_s, quality_ok, reward, is_exploration)
            VALUES (?, ?, ?, ?, 1, ?, ?, 1, ?, ?)
            """,
            (call_id, parent_id, slot, _days_ago_iso(days_ago, hour), duration, voiced, reward, 1 if slot == "afternoon" else 0),
        )

        f0_mean = 196.0 + noise * 12 if is_baseline else 186.0 + noise * 8
        f0_sd = 26.5 + noise * 6 if is_baseline else 16.5 + noise * 2
        jitter = 0.011 if is_baseline else 0.014
        shimmer = 0.042 if is_baseline else 0.051
        hnr = 16.2 if is_baseline else 14.1
        pause_ratio = 0.23 + noise * 0.05 if is_baseline else 0.39 + abs(noise) * 0.06
        speech_rate = 2.85 + noise if is_baseline else 2.18 + noise * 0.5
        pos_ratio = 0.14 if is_baseline else 0.06
        neg_ratio = 0.03 if is_baseline else 0.09
        minimal_ratio = 0.12 if is_baseline else 0.42
        arousal = 0.62 if is_baseline else 0.38
        valence = 0.66 if is_baseline else 0.41

        conn.execute(
            """
            INSERT INTO call_features (
                call_id, parent_id, date, f0_mean, f0_sd, jitter, shimmer, hnr,
                pause_ratio, speech_rate, pos_word_ratio, neg_word_ratio,
                minimal_reply_ratio, arousal_score, valence_score, quality_ok
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
            """,
            (
                call_id,
                parent_id,
                _date_days_ago(days_ago),
                round(f0_mean, 2),
                round(f0_sd, 2),
                round(jitter, 4),
                round(shimmer, 4),
                round(hnr, 2),
                round(pause_ratio, 3),
                round(speech_rate, 2),
                round(pos_ratio, 3),
                round(neg_ratio, 3),
                round(minimal_ratio, 3),
                round(arousal, 3),
                round(valence, 3),
            ),
        )

    conn.executemany(
        """
        INSERT INTO events (event_id, parent_id, type, payload_json, ts, shareable)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        [
            ("evt_seed_01", parent_id, "medicine_confirmed", json.dumps({"item_id": "med_01", "drug_name": "Amlodipine 5 mg", "how": "strip_verified"}), _days_ago_iso(0, 8), 1),
            ("evt_seed_02", parent_id, "medicine_confirmed", json.dumps({"item_id": "med_02", "drug_name": "Metformin 500 mg", "how": "voice"}), _days_ago_iso(0, 14), 1),
            ("evt_seed_03", parent_id, "call_completed", json.dumps({"duration_s": 92, "slot": "evening", "quality_ok": True}), _days_ago_iso(0, 18), 1),
            ("evt_seed_04", parent_id, "parent_request", json.dumps({"label": "Poochha ki weekend par video call kab hogi"}), _days_ago_iso(0, 18), 1),
            ("evt_seed_05", parent_id, "hold_back", json.dumps({"item_ref": "Ghar ke paise ki chinta (parent said: ye mat batana)"}), _days_ago_iso(0, 18), 0),
        ],
    )
    conn.commit()
