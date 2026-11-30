"""Deterministic Pill-Strip OCR Parser, Pillow+NumPy Image Quality Gate, and Fuzzy Matcher (U2)."""

from __future__ import annotations

import base64
import io
import re
import sqlite3
import threading
import uuid
from datetime import datetime, timezone

import cv2
import numpy as np
import requests
from PIL import Image, ImageOps

from app.services.tts_service import to_hindi_speech_script
from app.utils.fuzzy import normalize_text, similarity_ratio

try:
    from rapidocr_onnxruntime import RapidOCR
except Exception:
    RapidOCR = None  # type: ignore[assignment]

_RAPID_OCR_INSTANCE = None
_OCR_LOCK = threading.Lock()


def _get_rapid_ocr():
    global _RAPID_OCR_INSTANCE
    if _RAPID_OCR_INSTANCE is None and RapidOCR is not None:
        _RAPID_OCR_INSTANCE = RapidOCR(text_score=0.25, box_thresh=0.25, unclip_ratio=1.8)
    return _RAPID_OCR_INSTANCE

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
    r"(?:EXP\.?|Expiry|Use\s*before|Best\s*before)\s*[:\-.]?\s*([A-Za-z]{3,9}\.?\s*\d{2,4}|\d{1,2}[/\-]\d{2,4})",
    re.IGNORECASE,
)
_STRENGTH_REGEX = re.compile(r"(\d+(?:\.\d+)?)\s*(mg|mcg|µg|ug|g|ml|iu)\b", re.IGNORECASE)
_BOILERPLATE_RE = re.compile(
    r"\b(warning|schedule|dosage|store|keep\s+out|manufactured|mfg\.?\s*lic|batch|b\.?\s*no|m\.?\s*r\.?\s*p|incl\.?\s*of|registered\s+medical|physician|children|protect\s+from|moisture|coated\s+tablet\s+contains)\b",
    re.IGNORECASE,
)


def _clean_ocr_text_line(line: str) -> str:
    cleaned = re.sub(r"\s+", " ", line).strip()
    cleaned = re.sub(r"([a-z])([A-Z])", r"\1 \2", cleaned)
    cleaned = re.sub(r"(?i)([a-z])(tablets?|capsules?|syrup)\b", r"\1 \2", cleaned)
    cleaned = re.sub(r"(?i)(tablets?|capsules?|syrup)\s*(usp|usr|ip|bp)\b", r"\1 \2", cleaned)
    cleaned = re.sub(r"(?i)\b(tablets?|capsules?)\s+us[pr]\b", r"\1 USP", cleaned)
    cleaned = re.sub(r"\bTabl[ae]ts?\s*I\.?P\.?\b", "Tablets IP", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bTabkets\s*I\.?P\.?\b", "Tablets IP", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"([A-Za-z])(\d+(?:\.\d+)?)\s*(mg|mcg|ml)\b", r"\1 \2 \3", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"(\d)\s*(mg|mcg|ml)\b", r"\1 \2", cleaned, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", cleaned).strip()


def _decode_rgb_white_bg(img_bytes: bytes) -> Image.Image:
    pil_img = ImageOps.exif_transpose(Image.open(io.BytesIO(img_bytes)))
    if pil_img.mode in ("RGBA", "LA") or (pil_img.mode == "P" and "transparency" in pil_img.info):
        rgba = pil_img.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        bg.paste(rgba, mask=rgba.split()[3])
        return bg.convert("RGB")
    return pil_img.convert("RGB")


def extract_strip_text_from_base64(
    image_b64: str,
    *,
    gemini_api_key: str | None = None,
) -> dict[str, object]:
    """
    Extracts printed label text directly from an uploaded medicine-strip photo.
    Uses local CPU RapidOCR (RGBA white-compositing, small-image upscaling, CLAHE foil boost,
    multi-angle 0/270/90/180 checks, and denoised foil fallback) + optional Gemini Vision OCR.
    """
    quality = compute_image_quality_from_base64(image_b64)
    raw = image_b64.split(",", 1)[1] if "," in image_b64 else image_b64
    img_bytes = base64.b64decode(raw)
    img = _decode_rgb_white_bg(img_bytes)
    orig_size = img.size
    if max(img.size) < 900:
        scale = 900.0 / max(img.size)
        img = img.resize((int(img.width * scale), int(img.height * scale)), Image.Resampling.LANCZOS)
    elif max(img.size) > 1280:
        img.thumbnail((1280, 1280), Image.Resampling.LANCZOS)

    lines: list[str] = []
    seen_norm: set[str] = set()
    engine = "unavailable"

    ocr = _get_rapid_ocr()
    if ocr is not None:
        engine = "rapidocr_onnx_cpu"
        bgr = np.ascontiguousarray(cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR))

        def _collect(arr: np.ndarray, min_conf: float = 0.42) -> None:
            with _OCR_LOCK:
                res, _ = ocr(np.ascontiguousarray(arr))
            for item in res or []:
                conf = float(item[2]) if len(item) > 2 else 1.0
                if conf < min_conf:
                    continue
                line = _clean_ocr_text_line(str(item[1] or ""))
                norm = line.lower()
                if len(line) >= 2 and norm not in seen_norm:
                    seen_norm.add(norm)
                    lines.append(line)

        # Pass 1: upright BGR + CLAHE foil enhancement
        _collect(bgr, min_conf=0.42)
        merged_0 = " | ".join(lines)
        if not lines or not (_STRENGTH_REGEX.search(merged_0) and _EXP_REGEX.search(merged_0)):
            gray0 = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            clahe0 = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8)).apply(gray0)
            _collect(clahe0, min_conf=0.45)

        # Pass 2: 270 / 90 rotated stamps (expiry / sideways label)
        for rot_code in (cv2.ROTATE_90_COUNTERCLOCKWISE, cv2.ROTATE_90_CLOCKWISE):
            merged_so_far = " | ".join(lines)
            if _STRENGTH_REGEX.search(merged_so_far) and _EXP_REGEX.search(merged_so_far):
                break
            _collect(cv2.rotate(bgr, rot_code), min_conf=0.48)

        # Pass 3: Fallback for heavy foil stipple/dots, upside-down 180 deg, or light-on-dark print
        if not lines:
            smooth = cv2.GaussianBlur(bgr, (3, 3), 0)
            _collect(smooth, min_conf=0.22)
            if not lines:
                _collect(cv2.rotate(smooth, cv2.ROTATE_180), min_conf=0.22)
            if not lines:
                gray_inv = 255 - cv2.cvtColor(smooth, cv2.COLOR_BGR2GRAY)
                _collect(gray_inv, min_conf=0.25)

    extracted_text = " | ".join(lines).strip()
    parsed = parse_strip_text(extracted_text)

    if gemini_api_key and (not extracted_text or parsed["strengthValue"] is None or not parsed["drugName"]):
        try:
            mime_type = "image/png" if "image/png" in image_b64[:40].lower() else "image/jpeg"
            resp = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={gemini_api_key.strip()}",
                headers={"Content-Type": "application/json"},
                json={
                    "contents": [
                        {
                            "parts": [
                                {
                                    "text": (
                                        "Transcribe ONLY the exact printed English medicine name, dosage strength (e.g. 5 mg, 400 mg), "
                                        "and expiry date (e.g. EXP 12/2020) visible on this medicine strip photo on a single line. "
                                        "Do not guess missing characters and do not give medical advice."
                                    )
                                },
                                {"inline_data": {"mime_type": mime_type, "data": raw}},
                            ]
                        }
                    ],
                    "generationConfig": {"maxOutputTokens": 120, "temperature": 0.0},
                },
                timeout=10,
            )
            if resp.ok:
                cands = resp.json().get("candidates", [])
                if cands:
                    vis_text = "".join(p.get("text", "") for p in cands[0].get("content", {}).get("parts", [])).strip()
                    if vis_text:
                        extracted_text = _clean_ocr_text_line(vis_text)
                        parsed = parse_strip_text(extracted_text)
                        engine = "gemini_vision_ocr"
        except Exception:
            pass

    print(
        f"[strip_ocr] orig={orig_size} blur={quality['blurScore']} glare={quality['glareFraction']} engine={engine} lines={len(lines)} drug={parsed.get('drugName')!r}",
        flush=True,
    )
    return {
        "extractedText": extracted_text,
        "engine": engine,
        "parsed": parsed,
        "imageQuality": quality,
    }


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
    # True blown-out flash glare: clipped white (>=253) with near-zero local texture
    glare_fraction = float(np.mean((gray >= 253.0) & (np.abs(laplacian) < 3.0)))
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

    segments = [seg.strip() for seg in re.split(r"[\n|]+", text) if seg.strip()]
    best_segment = text
    if len(segments) > 1:
        def _seg_score(seg: str) -> int:
            score = 0
            if _STRENGTH_REGEX.search(seg):
                score += 4
            if re.search(r"\b(tablets?|capsules?|syrup|ip|bp|usp)\b", seg, re.IGNORECASE):
                score += 3
            if _BOILERPLATE_RE.search(seg):
                score -= 5
            return score

        ranked = sorted(segments, key=_seg_score, reverse=True)
        if _seg_score(ranked[0]) > 0:
            best_segment = ranked[0]

    name_candidate = _EXP_REGEX.sub(" ", best_segment)
    name_candidate = _STRENGTH_REGEX.sub(" ", name_candidate)
    name_candidate = _BOILERPLATE_RE.sub(" ", name_candidate)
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
    gemini_api_key: str | None = None,
) -> dict[str, object]:
    now = datetime.now(timezone.utc).isoformat()
    image_quality_source = "numeric_input"
    ocr_engine = "manual_or_preset"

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
            "extractedText": ocr_text,
            "ocrEngine": ocr_engine,
            "parsed": None,
            "imageQuality": {"blurScore": blur_score, "glareFraction": glare_fraction, "source": image_quality_source},
            "guardrailsTriggered": ["G4"],
        }

    if image_base64 and not str(ocr_text or "").strip():
        try:
            ocr_out = extract_strip_text_from_base64(image_base64, gemini_api_key=gemini_api_key)
            ocr_text = str(ocr_out.get("extractedText") or "")
            ocr_engine = str(ocr_out.get("engine") or "rapidocr_onnx_cpu")
        except Exception:
            ocr_engine = "ocr_error"

    parsed = parse_strip_text(ocr_text)
    if not parsed["drugName"]:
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
                "unknown",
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
            "extractedText": ocr_text,
            "ocrEngine": ocr_engine,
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
    strength_missing = parsed["strengthValue"] is None
    printed_strength = (
        f"{parsed['strengthValue']:g} {parsed['strengthUnit']}"
        if not strength_missing
        else "Not clearly visible"
    )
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
            (
                f"Yeh strip kehti hai {canonical_name}, expiry {parsed['expiryRaw']} (mg power saaf nahi dikh rahi). "
                "Yeh aapke schedule mein nahi mili. Main aapke bete/beti ko phone laga dun?"
            )
            if strength_missing
            else (
                f"Yeh strip kehti hai {canonical_name} {printed_strength}, expiry {parsed['expiryRaw']}. "
                "Yeh aapke schedule mein nahi mili. Main aapke bete/beti ko phone laga dun?"
            )
        )
    elif strength_missing:
        status = "low_confidence"
        offer_family_call = True
        guardrails_triggered.append("G4")
        spoken_message = (
            f"Strip par {top1['item']['drug_name']} likha dikh raha hai, lekin iski mg power saaf nahi padh paaya. "
            "Kripya thoda pass se photo lijiye ya main aapke bete/beti se poochh lun?"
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
        "extractedText": ocr_text,
        "ocrEngine": ocr_engine,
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
