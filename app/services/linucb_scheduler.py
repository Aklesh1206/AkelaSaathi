"""Upgrade 3: Circadian Proactive Check-In Scheduler (NumPy Disjoint LinUCB)."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone

import numpy as np

SOCIAL_ARMS = [
    {"id": "morning", "label": "Morning (10:00 AM)", "hour": 10},
    {"id": "afternoon", "label": "Afternoon (03:00 PM)", "hour": 15},
    {"id": "evening", "label": "Evening (06:00 PM)", "hour": 18},
    {"id": "late_evening", "label": "Late Evening (08:30 PM)", "hour": 20},
]

CONTEXT_DIM = 4  # [bias, is_weekday, is_festival, days_since_long_call_norm]
LAMBDA = 1.0
ALPHA = 0.65


def build_context_vector(
    *, is_weekday: bool = True, is_festival: bool = False, days_since_long_call: int = 2
) -> np.ndarray:
    return np.array(
        [1.0, 1.0 if is_weekday else 0.0, 1.0 if is_festival else 0.0, min(1.0, max(0.0, days_since_long_call / 7.0))],
        dtype=np.float64,
    )


def _ensure_arm_state(db: sqlite3.Connection, parent_id: str) -> None:
    existing = db.execute("SELECT COUNT(*) FROM bandit_state WHERE parent_id = ?", (parent_id,)).fetchone()[0]
    if existing == len(SOCIAL_ARMS):
        return

    now = datetime.now(timezone.utc).isoformat()
    eye_json = json.dumps((np.eye(CONTEXT_DIM) * LAMBDA).tolist())
    zero_json = json.dumps(np.zeros(CONTEXT_DIM).tolist())

    for arm in SOCIAL_ARMS:
        db.execute(
            """
            INSERT OR IGNORE INTO bandit_state (parent_id, arm, A_json, b_json, n, updated_at)
            VALUES (?, ?, ?, ?, 0, ?)
            """,
            (parent_id, arm["id"], eye_json, zero_json, now),
        )
    db.commit()

    seeded = db.execute("SELECT slot, reward FROM calls WHERE parent_id = ?", (parent_id,)).fetchall()
    ctx = build_context_vector(is_weekday=True, is_festival=False, days_since_long_call=1)
    for row in seeded:
        update_linucb(db, parent_id, row["slot"], ctx, float(row["reward"]), log_call_event=False)


def select_social_slot(db: sqlite3.Connection, parent_id: str, context_opts: dict | None = None) -> dict[str, object]:
    _ensure_arm_state(db, parent_id)
    parent = db.execute("SELECT preferred_override_slot FROM parents WHERE parent_id = ?", (parent_id,)).fetchone()
    blocks = {r["arm"]: r["reason"] for r in db.execute("SELECT arm, reason FROM slot_blocks WHERE parent_id = ?", (parent_id,)).fetchall()}

    opts = context_opts or {}
    x = build_context_vector(
        is_weekday=bool(opts.get("isWeekday", True)),
        is_festival=bool(opts.get("isFestival", False)),
        days_since_long_call=int(opts.get("daysSinceLongCall", 2)),
    )

    seven_days_ago = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    recent_explores = db.execute(
        "SELECT COUNT(*) FROM calls WHERE parent_id = ? AND is_exploration = 1 AND placed_at >= ?",
        (parent_id, seven_days_ago),
    ).fetchone()[0]

    states = db.execute("SELECT * FROM bandit_state WHERE parent_id = ?", (parent_id,)).fetchall()
    arm_scores = []
    label_map = {a["id"]: a["label"] for a in SOCIAL_ARMS}

    for row in states:
        a_mat = np.array(json.loads(row["A_json"]), dtype=np.float64)
        b_vec = np.array(json.loads(row["b_json"]), dtype=np.float64)
        a_inv = np.linalg.inv(a_mat)
        theta = a_inv @ b_vec
        exploit = float(theta @ x)
        explore = float(ALPHA * np.sqrt(max(0.0, float(x @ a_inv @ x))))
        ucb = exploit + explore
        arm_id = row["arm"]
        arm_scores.append(
            {
                "arm": arm_id,
                "label": label_map.get(arm_id, arm_id),
                "n": int(row["n"]),
                "exploit": round(exploit, 3),
                "explore": round(explore, 3),
                "ucb": round(ucb, 3),
                "blocked": arm_id in blocks,
                "blockReason": blocks.get(arm_id),
            }
        )

    eligible = [a for a in arm_scores if not a["blocked"]]
    sorted_ucb = sorted(eligible, key=lambda a: a["ucb"], reverse=True)
    sorted_exploit = sorted(eligible, key=lambda a: a["exploit"], reverse=True)

    chosen = sorted_ucb[0] if sorted_ucb else arm_scores[2]
    reason = "linucb_ucb"
    override_slot = parent["preferred_override_slot"] if parent else None

    if override_slot and override_slot not in blocks:
        chosen = next((a for a in arm_scores if a["arm"] == override_slot), chosen)
        reason = "family_override"
    elif recent_explores >= 1 and sorted_exploit and chosen["arm"] != sorted_exploit[0]["arm"]:
        chosen = sorted_exploit[0]
        reason = "exploitation_cap_enforced"

    return {
        "chosenSlot": chosen["arm"],
        "chosenLabel": chosen["label"],
        "selectionReason": reason,
        "familyOverride": override_slot,
        "explorationTrialsLast7Days": int(recent_explores),
        "explorationCapPerWeek": 1,
        "fixedMedicineNote": "Medicine reminders always stay at fixed family-set times (G3).",
        "arms": arm_scores,
    }


def update_linucb(
    db: sqlite3.Connection,
    parent_id: str,
    arm_id: str,
    context_vec: np.ndarray,
    reward: float,
    log_call_event: bool = True,
) -> dict[str, object] | None:
    row = db.execute("SELECT * FROM bandit_state WHERE parent_id = ? AND arm = ?", (parent_id, arm_id)).fetchone()
    if not row:
        return None

    a_mat = np.array(json.loads(row["A_json"]), dtype=np.float64) + np.outer(context_vec, context_vec)
    b_vec = np.array(json.loads(row["b_json"]), dtype=np.float64) + reward * context_vec
    now = datetime.now(timezone.utc).isoformat()

    db.execute(
        "UPDATE bandit_state SET A_json = ?, b_json = ?, n = n + 1, updated_at = ? WHERE parent_id = ? AND arm = ?",
        (json.dumps(a_mat.tolist()), json.dumps(b_vec.tolist()), now, parent_id, arm_id),
    )

    if log_call_event:
        duration = 110 if reward >= 1.0 else (35 if reward > 0 else 0)
        db.execute(
            """
            INSERT INTO calls (call_id, parent_id, slot, placed_at, answered, duration_s, voiced_s, quality_ok, reward, is_exploration)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
            """,
            (f"call_{uuid.uuid4().hex[:8]}", parent_id, arm_id, now, 1 if reward > 0 else 0, duration, round(duration * 0.6), 1 if duration >= 45 else 0, reward),
        )
    db.commit()
    return {"arm": arm_id, "reward": reward}


def block_slot(db: sqlite3.Connection, parent_id: str, arm_id: str, reason: str = "parent") -> None:
    now = datetime.now(timezone.utc).isoformat()
    db.execute(
        """
        INSERT INTO slot_blocks (parent_id, arm, reason, created_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(parent_id, arm) DO UPDATE SET reason = excluded.reason, created_at = excluded.created_at
        """,
        (parent_id, arm_id, reason, now),
    )
    db.execute(
        "INSERT INTO events (event_id, parent_id, type, payload_json, ts, shareable) VALUES (?, ?, 'parent_request', ?, ?, 1)",
        (f"evt_{uuid.uuid4().hex[:8]}", parent_id, json.dumps({"label": f"Slot blocked: {arm_id} ({reason})"}), now),
    )
    db.commit()


def unblock_slot(db: sqlite3.Connection, parent_id: str, arm_id: str) -> None:
    db.execute("DELETE FROM slot_blocks WHERE parent_id = ? AND arm = ?", (parent_id, arm_id))
    db.commit()


def set_family_slot_override(db: sqlite3.Connection, parent_id: str, slot_id_or_none: str | None) -> None:
    db.execute("UPDATE parents SET preferred_override_slot = ? WHERE parent_id = ?", (slot_id_or_none or None, parent_id))
    db.commit()


def run_bandit_replay_simulation(*, num_parents: int = 50, days: int = 30) -> dict[str, object]:
    """Offline 50-parent x 30-day replay comparing NumPy LinUCB vs Fixed 6 PM vs Random."""
    rng = np.random.default_rng(4219)
    n_arms = len(SOCIAL_ARMS)
    daily_lin = np.zeros(days, dtype=np.float64)
    daily_fix = np.zeros(days, dtype=np.float64)
    daily_rnd = np.zeros(days, dtype=np.float64)

    for _ in range(num_parents):
        true_probs = rng.uniform(0.18, 0.43, size=n_arms)
        fav = int(rng.integers(0, n_arms))
        true_probs[fav] = float(rng.uniform(0.78, 0.96))

        a_mats = [np.eye(CONTEXT_DIM) * LAMBDA for _ in range(n_arms)]
        b_vecs = [np.zeros(CONTEXT_DIM) for _ in range(n_arms)]

        for d in range(days):
            is_weekday = (d % 7) < 5
            x = build_context_vector(is_weekday=is_weekday, is_festival=(d % 14 == 0), days_since_long_call=d % 4)
            draw = float(rng.random())

            def reward_for(arm_idx: int) -> float:
                prob = min(0.97, float(true_probs[arm_idx]) + (0.03 if is_weekday else -0.04))
                if draw < prob * 0.8:
                    return 1.0
                if draw < prob:
                    return 0.3
                return 0.0

            best_idx = 0
            best_ucb = -1e9
            for idx in range(n_arms):
                a_inv = np.linalg.inv(a_mats[idx])
                theta = a_inv @ b_vecs[idx]
                ucb = float(theta @ x + ALPHA * np.sqrt(max(0.0, float(x @ a_inv @ x))))
                if ucb > best_ucb:
                    best_ucb = ucb
                    best_idx = idx

            r_lin = reward_for(best_idx)
            a_mats[best_idx] += np.outer(x, x)
            b_vecs[best_idx] += r_lin * x

            r_fix = reward_for(2)  # Fixed 6 PM
            r_rnd = reward_for(int(rng.integers(0, n_arms)))

            daily_lin[d] += r_lin
            daily_fix[d] += r_fix
            daily_rnd[d] += r_rnd

    run_lin = np.cumsum(daily_lin / num_parents)
    run_fix = np.cumsum(daily_fix / num_parents)
    run_rnd = np.cumsum(daily_rnd / num_parents)

    curve = [
        {
            "day": d + 1,
            "linucbAvgReward": round(float(run_lin[d] / (d + 1)), 3),
            "fixedAvgReward": round(float(run_fix[d] / (d + 1)), 3),
            "randomAvgReward": round(float(run_rnd[d] / (d + 1)), 3),
        }
        for d in range(days)
    ]

    mean_lin = float(np.sum(daily_lin) / (num_parents * days))
    mean_fix = float(np.sum(daily_fix) / (num_parents * days))
    mean_rnd = float(np.sum(daily_rnd) / (num_parents * days))
    gain_pct = ((mean_lin - mean_fix) / max(mean_fix, 1e-6)) * 100.0

    return {
        "numParents": num_parents,
        "days": days,
        "linucbMeanReward": round(mean_lin, 3),
        "fixedEveningMeanReward": round(mean_fix, 3),
        "randomMeanReward": round(mean_rnd, 3),
        "improvementVsFixedPct": round(gain_pct, 1),
        "curve": curve,
    }
