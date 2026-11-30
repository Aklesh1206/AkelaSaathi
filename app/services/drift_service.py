"""Upgrade 1: Acoustic Loneliness & Affect Drift Detection Service."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone

import numpy as np

from app.db.database import resolve_parent_addressing
from app.ml.audio_features import (
    AFFECT_SIDE_CHANNEL,
    detect_call_pattern_anomaly,
    extract_lexical_features,
    extract_wav_acoustics,
)

FEATURE_GROUPS = {
    "prosody": [("f0_sd", True), ("hnr", True), ("jitter", False)],
    "timing": [("pause_ratio", False), ("speech_rate", True)],
    "word_choice": [("pos_word_ratio", True), ("neg_word_ratio", False), ("minimal_reply_ratio", False)],
}

ALL_FEATURE_KEYS = [
    "f0_mean", "f0_sd", "jitter", "shimmer", "hnr",
    "pause_ratio", "speech_rate", "pos_word_ratio", "neg_word_ratio", "minimal_reply_ratio",
]

CUSUM_K = 0.5
CUSUM_H = 4.0
BASELINE_REQUIRED_CALLS = 10


def evaluate_audio_quality(*, voiced_seconds: float = 60.0, snr_db: float = 22.0, clipping_ratio: float = 0.0) -> dict[str, object]:
    reasons = []
    if voiced_seconds < 30.0:
        reasons.append("voiced_duration_under_30s")
    if snr_db < 10.0:
        reasons.append("low_snr_background_noise")
    if clipping_ratio > 0.05:
        reasons.append("audio_clipping_detected")
    return {"qualityOk": len(reasons) == 0, "reasons": reasons}


def recompute_parent_drift(db: sqlite3.Connection, parent_id: str) -> dict[str, object]:
    parent_row = db.execute("SELECT name, gender, salutation FROM parents WHERE parent_id = ?", (parent_id,)).fetchone()
    parent_gender, parent_sal = resolve_parent_addressing(parent_row)

    consent = db.execute(
        "SELECT granted FROM consents WHERE parent_id = ? AND scope = 'call_features' ORDER BY granted_at DESC LIMIT 1",
        (parent_id,),
    ).fetchone()

    if consent and not consent["granted"]:
        return {
            "status": "consent_withdrawn",
            "baselineCalls": 0,
            "requiredCalls": BASELINE_REQUIRED_CALLS,
            "driftFlagged": False,
            "flaggedGroups": [],
            "groups": {},
            "history": [],
            "callPatternAnomaly": {"anomaly": False},
            "trendCard": {
                "headline": "Voice pattern tracking paused (parent withdrew consent).",
                "opener": f"{parent_sal} ko pyaar se call karke haal-chaal poochh lijiye.",
                "disclaimer": "Non-clinical companion signal only.",
            },
        }

    quality_rows = [
        dict(r)
        for r in db.execute(
            "SELECT * FROM call_features WHERE parent_id = ? AND quality_ok = 1 ORDER BY date ASC, call_id ASC",
            (parent_id,),
        ).fetchall()
    ]

    if len(quality_rows) < BASELINE_REQUIRED_CALLS:
        return {
            "status": "collecting",
            "baselineCalls": len(quality_rows),
            "requiredCalls": BASELINE_REQUIRED_CALLS,
            "driftFlagged": False,
            "flaggedGroups": [],
            "groups": {},
            "history": quality_rows,
            "callPatternAnomaly": {"anomaly": False},
            "trendCard": {
                "headline": f"Baseline collecting ({len(quality_rows)}/{BASELINE_REQUIRED_CALLS} calm calls recorded).",
                "opener": "Abhi baseline ban raha hai — roz ki tarah pyaar se baat karte rahiye.",
                "disclaimer": "Never outputs a drift score before 10 calm calls.",
            },
        }

    baseline_rows = quality_rows[:BASELINE_REQUIRED_CALLS]
    baseline_stats: dict[str, tuple[float, float]] = {}

    for key in ALL_FEATURE_KEYS:
        vals = np.array([float(r[key]) for r in baseline_rows], dtype=np.float64)
        mean = float(np.mean(vals))
        std = max(float(np.std(vals, ddof=1)), 1e-4)
        baseline_stats[key] = (mean, std)
        db.execute(
            """
            INSERT INTO baselines (parent_id, feature, mean, std, n_calls, frozen)
            VALUES (?, ?, ?, ?, ?, 1)
            ON CONFLICT(parent_id, feature) DO UPDATE SET
                mean = excluded.mean, std = excluded.std, n_calls = excluded.n_calls, frozen = 1
            """,
            (parent_id, key, mean, std, BASELINE_REQUIRED_CALLS),
        )

    db.execute("DELETE FROM drift_scores WHERE parent_id = ?", (parent_id,))

    history_by_date: dict[str, dict] = {}
    for row in quality_rows:
        history_by_date[row["date"]] = {
            "date": row["date"],
            "f0_sd": row["f0_sd"],
            "pause_ratio": row["pause_ratio"],
            "speech_rate": row["speech_rate"],
            "arousal_score": row["arousal_score"],
            "valence_score": row["valence_score"],
            "groups": {},
        }

    group_summaries: dict[str, dict] = {}
    flagged_groups: list[str] = []

    for group_name, specs in FEATURE_GROUPS.items():
        cusum = 0.0
        z_hist: list[float] = []
        elevated_flags: list[int] = []

        for row in quality_rows:
            zs = []
            for key, invert in specs:
                mean, std = baseline_stats[key]
                raw_z = (float(row[key]) - mean) / std
                zs.append(-raw_z if invert else raw_z)
            group_z = round(float(np.mean(zs)), 3)
            z_hist.append(group_z)

            cusum = round(max(0.0, cusum + (group_z - CUSUM_K)), 3)
            rolling7 = round(float(np.mean(z_hist[-7:])), 3)
            elevated = 1 if (group_z >= 1.0 or cusum >= CUSUM_H) else 0
            elevated_flags.append(elevated)
            persistent = 1 if (sum(elevated_flags[-7:]) >= 5 and cusum >= CUSUM_H) else 0

            db.execute(
                """
                INSERT INTO drift_scores (parent_id, date, feature_group, z, cusum, rolling7, flag)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(parent_id, date, feature_group) DO UPDATE SET
                    z = excluded.z,
                    cusum = excluded.cusum,
                    rolling7 = excluded.rolling7,
                    flag = excluded.flag
                """,
                (parent_id, row["date"], group_name, group_z, cusum, rolling7, persistent),
            )
            history_by_date[row["date"]]["groups"][group_name] = {
                "z": group_z,
                "cusum": cusum,
                "rolling7": rolling7,
                "flag": persistent,
            }

        recent_elevated = sum(elevated_flags[-7:])
        latest_date = quality_rows[-1]["date"]
        latest_group = history_by_date[latest_date]["groups"][group_name]
        is_persistent = recent_elevated >= 5 and latest_group["cusum"] >= CUSUM_H
        if is_persistent:
            flagged_groups.append(group_name)

        group_summaries[group_name] = {
            "cusum": latest_group["cusum"],
            "rolling7": latest_group["rolling7"],
            "elevatedDaysInLast7": recent_elevated,
            "persistentFlag": is_persistent,
        }

    db.commit()

    all_calls = [
        dict(r)
        for r in db.execute(
            "SELECT slot, duration_s, answered FROM calls WHERE parent_id = ? ORDER BY placed_at ASC",
            (parent_id,),
        ).fetchall()
    ]
    call_anomaly = detect_call_pattern_anomaly(all_calls)
    any_flagged = len(flagged_groups) > 0

    flagged_opener = (
        f"{parent_sal}, aaj walk par gaye the kya? Shaam ko chai ke saath thodi der baat karein?"
        if parent_gender == "male"
        else f"{parent_sal}, aaj mandir gayi thi kya? Shaam ko chai ke saath thodi der baat karein?"
    )
    trend_card = (
        {
            "headline": f"Is hafte {parent_sal} ki awaaz thodi shaant lagi (5+ dinon se dheemi pacing aur kam pitch badlaav).",
            "opener": flagged_opener,
            "disclaimer": "Non-clinical wellbeing signal — not a diagnosis or clinical score.",
        }
        if any_flagged
        else {
            "headline": f"{parent_sal} ki awaaz aur baat karne ki laya is hafte apni aam baseline ke kareeb hai.",
            "opener": f"{parent_sal} se poochhiye ki aaj dopahar mein kya khaana bana.",
            "disclaimer": "Non-clinical wellbeing signal — not a diagnosis or clinical score.",
        }
    )

    latest_row = quality_rows[-1]
    return {
        "status": "drift_observed" if any_flagged else "stable",
        "baselineCalls": BASELINE_REQUIRED_CALLS,
        "totalQualityCalls": len(quality_rows),
        "requiredCalls": BASELINE_REQUIRED_CALLS,
        "driftFlagged": any_flagged,
        "flaggedGroups": flagged_groups,
        "callPatternAnomaly": call_anomaly,
        "latestAffectSideChannel": {
            "model": "sklearn.Ridge (RAVDESS-aligned side-channel)",
            "arousal": latest_row["arousal_score"],
            "valence": latest_row["valence_score"],
        },
        "groups": group_summaries,
        "history": list(history_by_date.values()),
        "trendCard": trend_card,
    }


def record_call_features(
    db: sqlite3.Connection,
    parent_id: str,
    *,
    slot: str = "evening",
    duration_seconds: int = 95,
    voiced_seconds: int = 60,
    snr_db: float = 21.0,
    clipping_ratio: float = 0.0,
    transcript: str = "",
    affect_mode: str = "calm",
    wav_bytes: bytes | None = None,
    date_str: str | None = None,
) -> dict[str, object]:
    now = datetime.now(timezone.utc)
    date_val = date_str or now.strftime("%Y-%m-%d")
    call_id = f"call_{uuid.uuid4().hex[:8]}"

    wav_feats = extract_wav_acoustics(wav_bytes) if wav_bytes else None
    if wav_feats:
        duration_seconds = int(wav_feats["duration_s"])
        voiced_seconds = int(wav_feats["voiced_s"])
        snr_db = wav_feats["snr_db"]
        clipping_ratio = wav_feats["clipping_ratio"]

    quality = evaluate_audio_quality(
        voiced_seconds=float(voiced_seconds),
        snr_db=float(snr_db),
        clipping_ratio=float(clipping_ratio),
    )
    lexical = extract_lexical_features(transcript)
    answered = 1 if duration_seconds > 0 else 0
    reward = 0.0 if not answered else (1.0 if duration_seconds >= 60 else 0.3)

    db.execute(
        """
        INSERT INTO calls (call_id, parent_id, slot, placed_at, answered, duration_s, voiced_s, quality_ok, reward, is_exploration)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
        """,
        (call_id, parent_id, slot, now.isoformat(), answered, duration_seconds, voiced_seconds, 1 if quality["qualityOk"] else 0, reward),
    )

    if wav_feats:
        f0_mean = wav_feats["f0_mean"]
        f0_sd = wav_feats["f0_sd"]
        jitter = wav_feats["jitter"]
        shimmer = wav_feats["shimmer"]
        hnr = wav_feats["hnr"]
        pause_ratio = wav_feats["pause_ratio"]
        speech_rate = wav_feats["speech_rate"]
    else:
        quiet = affect_mode == "quiet"
        f0_mean = 185.2 if quiet else 196.4
        f0_sd = 15.8 if quiet else 26.2
        jitter = 0.015 if quiet else 0.011
        shimmer = 0.053 if quiet else 0.041
        hnr = 13.8 if quiet else 16.4
        pause_ratio = 0.42 if quiet else 0.22
        speech_rate = 2.10 if quiet else 2.85

    affect = AFFECT_SIDE_CHANNEL.predict(f0_sd, hnr, jitter, pause_ratio, speech_rate)
    minimal_ratio = max(lexical["minimal_reply_ratio"], 0.45) if affect_mode == "quiet" else lexical["minimal_reply_ratio"]

    db.execute(
        """
        INSERT INTO call_features (
            call_id, parent_id, date, f0_mean, f0_sd, jitter, shimmer, hnr,
            pause_ratio, speech_rate, pos_word_ratio, neg_word_ratio,
            minimal_reply_ratio, arousal_score, valence_score, quality_ok
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            call_id, parent_id, date_val, f0_mean, f0_sd, jitter, shimmer, hnr,
            pause_ratio, speech_rate, lexical["pos_word_ratio"], lexical["neg_word_ratio"],
            minimal_ratio, affect["arousal"], affect["valence"], 1 if quality["qualityOk"] else 0,
        ),
    )
    db.commit()

    drift_report = recompute_parent_drift(db, parent_id)
    if drift_report["driftFlagged"]:
        db.execute(
            """
            INSERT INTO events (event_id, parent_id, type, payload_json, ts, shareable)
            VALUES (?, ?, 'drift_flag', ?, ?, 1)
            """,
            (
                f"evt_{uuid.uuid4().hex[:8]}",
                parent_id,
                json.dumps({"groups": drift_report["flaggedGroups"], "headline": drift_report["trendCard"]["headline"]}),
                now.isoformat(),
            ),
        )
        db.commit()

    return {
        "callId": call_id,
        "quality": quality,
        "acousticSource": "wav_numpy_scipy" if wav_feats else "text_affect_profile",
        "affectSideChannel": affect,
        "driftReport": drift_report,
    }
