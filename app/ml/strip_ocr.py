"""Deterministic Pill-Strip OCR Parser, Pillow+NumPy Image Quality Gate, and Fuzzy Matcher (U2)."""

from __future__ import annotations

import base64
import io
import re
import sqlite3
import uuid
from datetime import datetime, timezone

import numpy as np
from PIL import Image

from app.services.tts_service import to_hindi_speech_script
from app.utils.fuzzy import normalize_text, similarity_ratio

_MONTH_MAP = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

_EXP_REGEX = re.compile(
    r"(?:EXP|Exp\.?|Expiry|Use\s*before|Best\s*before)\s*[:\-]?\s*([A-Za-z]{3,9}\.?\s*\d{2,4}|\d{1,2}[/\-]\d{2,4})",
    re.IGNORECASE,
)
_STRENGTH_REGEX = re.compile(r"(\d+(?:\.\d+)?)\s*(mg|mcg|µg|ug|g|ml|iu)\b", re.IGNORECASE)


def compute_image_quality_from_base64(image_b64: str) -> dict[str, float]:
    """
    Computes real Laplacian variance blur score and glare fraction using Pillow + NumPy.
    """
    raw = image_b64.split(",", 1)[1] if "," in image_b64 else image_b64
    img_bytes = base64.b64decode(raw)
    img = Image.open(io.BytesIO(img_bytes)).convert("L")
    img.thumbnail((480, 480))
    gray = np.asarray(img, dtype=np.float32)

    # 2D discrete Laplacian: 4*center - up - down - left - right
    padded = np.pad(gray, 1, mode="edge")
    laplacian = (
        4.0 * padded[1:-1, 1:-1]
        - padded[:-2, 1:-1]
        - padded[2:, 1:-1]
        - padded[1:-1, :-2]
        - padded[1:-1, 2:]
    )
    blur_score = float(np.var(laplacian))
    glare_fraction = float(np.mean(gray > 245.0))
    return {
        "blurScore": round(blur_score, 2),
        "glareFraction": round(glare_fraction, 4),
    }


def parse_strip_text(raw_text: str | None) -> dict[str, object]:
    text = str(raw_text or "").strip()
    strength_match = _STRENGTH_REGEX.search(text)
    strength_value = float(strength_match.group(1)) if strength_match else None
    strength_unit = (
        strength_match.group(2).lower().replace("ug", "mcg").replace("µg", "mcg")
        if strength_match
        else None
    )

    expiry_raw = ""
    expiry_dt = None
    is_expired = False

    exp_match = _EXP_REGEX.search(text)
    if exp_match:
        expiry_raw = exp_match.group(1).strip()
        slash_m = re.match(r"^(\d{1,2})[/\-](\d{2,4})$", expiry_raw)
        word_m = re.match(r"^([A-Za-z]{3,9})\.?\s*(\d{2,4})$", expiry_raw)
        year = None
        month = None
        if slash_m:
            month = int(slash_m.group(1))
            year = int(slash_m.group(2))
        elif word_m:
            month = _MONTH_MAP.get(word_m.group(1).lower())
            year = int(word_m.group(2))

        if year is not None and month is not None and 1 <= month <= 12:
            if year < 100:
                year += 2000
            # Approximate month-end expiry
            next_month = month + 1 if month < 12 else 1
            next_year = year if month < 12 else year + 1
            expiry_dt = datetime(next_year, next_month, 1, tzinfo=timezone.utc)
            is_expired = expiry_dt < datetime.now(timezone.utc)

    name_candidate = _EXP_REGEX.sub(" ", text)
    name_candidate = _STRENGTH_REGEX.sub(" ", name_candidate)
    name_candidate = re.sub(r"\b(tablets?|capsules?|ip|bp|usp|rx|batch|mfg|mrp|rs)\b", " ", name_candidate, flags=re.IGNORECASE)
    name_candidate = re.sub(r"[^A-Za-z\s\-]", " ", name_candidate)
    name_candidate = re.sub(r"\s+", " ", name_candidate).strip()
    tokens = name_candidate.split()
    if len(tokens) > 3:
        name_candidate = " ".join(tokens[:3])

    return {
        "rawText": text,
        "drugName": name_candidate,
        "strengthValue": strength_value,
        "strengthUnit": strength_unit,
        "expiryRaw": expiry_raw or "Not clearly printed",
        "expiryIso": expiry_dt.strftime("%Y-%m-%d") if expiry_dt else None,
        "isExpired": is_expired,
    }


def verify_medicine_strip(
    db: sqlite3.Connection,
    parent_id: str,
    *,
    ocr_text: str = "",
    blur_score: float = 160.0,
    glare_fraction: float = 0.02,
    retakes: int = 0,
    image_base64: str | None = None,
) -> dict[str, object]:
    now = datetime.now(timezone.utc).isoformat()
    image_quality_source = "numeric_input"

    if image_base64:
        try:
            q = compute_image_quality_from_base64(image_base64)
            blur_score = q["blurScore"]
            glare_fraction = q["glareFraction"]
            image_quality_source = "pillow_numpy_laplacian"
        except Exception:
            pass

    if blur_score < 60 or glare_fraction > 0.25:
        issue = "photo thodi dhundhli (blurry) hai" if blur_score < 60 else "strip par roshni ki chamak (glare) zyada hai"
        next_retakes = retakes + 1
        handoff = next_retakes > 2
        spoken_message = (
            "Strip saaf nahi dikh rahi hai. Main aapke bete/beti ko phone laga dun taaki woh madad kar sakein?"
            if handoff
            else f"Kripya strip ko seedha rakhiye, {issue}. Ek baar phir photo lijiye."
        )
        check_id = f"chk_{uuid.uuid4().hex[:8]}"
        db.execute(
            """
            INSERT INTO strip_checks (check_id, parent_id, ocr_name, ocr_strength, ocr_expiry, match_item_id, result, retakes, spoken_message, ts)
            VALUES (?, ?, '', '', '', NULL, ?, ?, ?, ?)
            """,
            (check_id, parent_id, "handoff_family" if handoff else "retake_requested", next_retakes, spoken_message, now),
        )
        db.commit()
        return {
            "checkId": check_id,
            "status": "handoff_family" if handoff else "retake_requested",
            "retakes": next_retakes,
            "offerFamilyCall": handoff,
            "spokenMessage": spoken_message,
            "parsed": None,
            "imageQuality": {"blurScore": blur_score, "glareFraction": glare_fraction, "source": image_quality_source},
            "guardrailsTriggered": ["G4"],
        }

    parsed = parse_strip_text(ocr_text)
    if not parsed["drugName"] or parsed["strengthValue"] is None:
        spoken_message = "Strip par dawai ka naam ya power saaf nahi padh paaya. Main aapke bete/beti ko phone laga dun?"
        check_id = f"chk_{uuid.uuid4().hex[:8]}"
        db.execute(
            """
            INSERT INTO strip_checks (check_id, parent_id, ocr_name, ocr_strength, ocr_expiry, match_item_id, result, retakes, spoken_message, ts)
            VALUES (?, ?, ?, ?, ?, NULL, 'unreadable', ?, ?, ?)
            """,
            (
                check_id,
                parent_id,
                str(parsed["drugName"] or "unknown"),
                f"{parsed['strengthValue']} {parsed['strengthUnit']}" if parsed["strengthValue"] else "unknown",
                str(parsed["expiryRaw"]),
                retakes,
                spoken_message,
                now,
            ),
        )
        db.commit()
        return {
            "checkId": check_id,
            "status": "unreadable",
            "offerFamilyCall": True,
            "spokenMessage": spoken_message,
            "parsed": parsed,
            "imageQuality": {"blurScore": blur_score, "glareFraction": glare_fraction, "source": image_quality_source},
            "guardrailsTriggered": ["G2", "G4"],
        }

    lexicon = [dict(r) for r in db.execute("SELECT * FROM drug_lexicon").fetchall()]
    lex_matches = sorted(
        (
            {
                "entry": row,
                "score": max(
                    similarity_ratio(str(parsed["drugName"]), row["composition_1"]),
                    similarity_ratio(str(parsed["drugName"]), re.sub(r"\d+", "", row["brand_name"])),
                ),
            }
            for row in lexicon
        ),
        key=lambda x: x["score"],
        reverse=True,
    )
    top_lex = lex_matches[0] if lex_matches else None
    second_distinct = next(
        (m for m in lex_matches if top_lex and m["entry"]["composition_1"] != top_lex["entry"]["composition_1"]),
        None,
    )
    lex_ambiguous = bool(top_lex and second_distinct and abs(top_lex["score"] - second_distinct["score"]) < 5.0)
    canonical_name = (
        top_lex["entry"]["composition_1"]
        if (top_lex and not lex_ambiguous and top_lex["score"] >= 82.0)
        else str(parsed["drugName"])
    )

    schedule = [dict(r) for r in db.execute("SELECT * FROM medicine_schedule WHERE parent_id = ? AND active = 1", (parent_id,)).fetchall()]
    raw_sorted = sorted(
        ({"item": it, "score": similarity_ratio(str(parsed["drugName"]), it["drug_name"])} for it in schedule),
        key=lambda x: x["score"],
        reverse=True,
    )
    raw_ambiguous = bool(len(raw_sorted) >= 2 and raw_sorted[0]["score"] >= 70.0 and abs(raw_sorted[0]["score"] - raw_sorted[1]["score"]) < 5.0)

    scored_schedule = sorted(
        (
            {
                "item": it,
                "score": (
                    similarity_ratio(str(parsed["drugName"]), it["drug_name"])
                    if raw_ambiguous
                    else max(similarity_ratio(str(parsed["drugName"]), it["drug_name"]), similarity_ratio(canonical_name, it["drug_name"]))
                ),
            }
            for it in schedule
        ),
        key=lambda x: x["score"],
        reverse=True,
    )

    top1 = scored_schedule[0] if scored_schedule else None
    top2 = scored_schedule[1] if len(scored_schedule) > 1 else None
    printed_strength = f"{parsed['strengthValue']:g} {parsed['strengthUnit']}"
    is_ambiguous = bool(top1 and top2 and top1["score"] >= 70.0 and abs(top1["score"] - top2["score"]) < 5.0)

    status = "no_match"
    spoken_message = ""
    match_item_id = None
    offer_family_call = False
    guardrails_triggered = ["G2"]
    if parsed["isExpired"]:
        guardrails_triggered.append("G12")

    if is_ambiguous:
        status = "ambiguous_ask_family"
        offer_family_call = True
        guardrails_triggered.extend(["G11", "G4"])
        spoken_message = (
            f"Yeh strip par {canonical_name} {printed_strength} dikh raha hai, lekin naam schedule ki do goliyon "
            f"({top1['item']['drug_name']} aur {top2['item']['drug_name']}) se milta-julta hai. "
            f"{'Expiry bhi nikal chuki hai — ' if parsed['isExpired'] else ''}Main aapke bete/beti ko phone laga dun?"
        )
    elif not top1 or top1["score"] < 75.0:
        status = "no_match"
        offer_family_call = True
        guardrails_triggered.append("G4")
        spoken_message = (
            f"Yeh strip kehti hai {canonical_name} {printed_strength}, expiry {parsed['expiryRaw']}. "
            "Yeh aapke schedule mein nahi mili. Main aapke bete/beti ko phone laga dun?"
        )
    elif top1["score"] < 90.0:
        status = "low_confidence"
        offer_family_call = True
        guardrails_triggered.append("G4")
        spoken_message = (
            f"Strip par {parsed['drugName']} {printed_strength} likha lagta hai (expiry {parsed['expiryRaw']}), "
            "par mujhe poora bharosa nahi hai. Main aapke bete/beti se poochh lun?"
        )
    else:
        exact_strength = (
            abs(float(top1["item"]["strength_value"]) - float(parsed["strengthValue"])) < 1e-6
            and normalize_text(top1["item"]["strength_unit"]) == normalize_text(str(parsed["strengthUnit"]))
        )
        match_item_id = top1["item"]["item_id"]
        if not exact_strength:
            status = "strength_mismatch"
            offer_family_call = True
            guardrails_triggered.append("G4")
            spoken_message = (
                f"Yeh strip par {top1['item']['drug_name']} {printed_strength} likha hai, expiry {parsed['expiryRaw']}, "
                f"lekin schedule mein {top1['item']['strength_value']:g} {top1['item']['strength_unit']} hai. Main aapke bete ko phone laga dun?"
            )
        elif parsed["isExpired"]:
            status = "expired_warning"
            offer_family_call = True
            spoken_message = (
                f"Savdhaan: yeh strip kehti hai {top1['item']['drug_name']} {printed_strength}, "
                f"lekin iski expiry {parsed['expiryRaw']} nikal chuki hai! Ise mat lijiye — kya main aapke bete ko phone laga dun?"
            )
        else:
            status = "verified_match"
            time_clean = str(top1["item"]["time_of_day"]).replace(" (Fixed)", "")
            spoken_message = (
                f"Yeh strip kehti hai {top1['item']['drug_name']} {printed_strength}, "
                f"expiry {parsed['expiryRaw']}, aur yeh aapki {time_clean} ki goli se match karti hai."
            )

    check_id = f"chk_{uuid.uuid4().hex[:8]}"
    db.execute(
        """
        INSERT INTO strip_checks (check_id, parent_id, ocr_name, ocr_strength, ocr_expiry, match_item_id, result, retakes, spoken_message, ts)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (check_id, parent_id, canonical_name, printed_strength, str(parsed["expiryRaw"]), match_item_id, status, retakes, spoken_message, now),
    )

    evt_type = "strip_verified" if status == "verified_match" else "strip_mismatch"
    db.execute(
        """
        INSERT INTO events (event_id, parent_id, type, payload_json, ts, shareable)
        VALUES (?, ?, ?, ?, ?, 1)
        """,
        (
            f"evt_{uuid.uuid4().hex[:8]}",
            parent_id,
            evt_type,
            json_dumps({"drug_name": canonical_name, "strength": printed_strength, "expiry": parsed["expiryRaw"], "result": status, "is_expired": parsed["isExpired"]}),
            now,
        ),
    )

    if status == "verified_match" and match_item_id:
        db.execute(
            """
            INSERT INTO events (event_id, parent_id, type, payload_json, ts, shareable)
            VALUES (?, ?, 'medicine_confirmed', ?, ?, 1)
            """,
            (
                f"evt_{uuid.uuid4().hex[:8]}",
                parent_id,
                json_dumps({"item_id": match_item_id, "drug_name": f"{top1['item']['drug_name']} {printed_strength}", "how": "strip_verified"}),
                now,
            ),
        )
    db.commit()

    return {
        "checkId": check_id,
        "status": status,
        "offerFamilyCall": offer_family_call,
        "spokenMessage": spoken_message,
        "speechText": to_hindi_speech_script(spoken_message),
        "parsed": {**parsed, "canonicalName": canonical_name, "printedStrength": printed_strength},
        "matchedScheduleItem": {**top1["item"], "score": top1["score"]} if top1 else None,
        "lexiconSuggestion": (
            {"brand": top_lex["entry"]["brand_name"], "composition": top_lex["entry"]["composition_1"], "score": top_lex["score"]}
            if top_lex
            else None
        ),
        "imageQuality": {"blurScore": blur_score, "glareFraction": glare_fraction, "source": image_quality_source},
        "guardrailsTriggered": guardrails_triggered,
    }


def json_dumps(obj: dict) -> str:
    import json
    return json.dumps(obj)


def search_drug_lexicon(db: sqlite3.Connection, query: str) -> list[dict]:
    q = normalize_text(query)
    rows = [dict(r) for r in db.execute("SELECT * FROM drug_lexicon").fetchall()]
    if not q:
        return rows[:10]
    return [r for r in rows if q in normalize_text(r["brand_name"]) or q in normalize_text(r["composition_1"])][:10]
