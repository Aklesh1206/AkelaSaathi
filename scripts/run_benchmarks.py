"""Reproducible CPU benchmark & validation suite for AkelaSaathi's implemented ML & safety modules."""

from __future__ import annotations

import base64
import io
import json
import sys
import time
import wave
from pathlib import Path

import numpy as np

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import get_config
from app.db.database import init_database
from app.ml.audio_features import extract_wav_acoustics
from app.ml.keyword_spotter import get_kws_model_summary, spot_distress_keyword
from app.ml.strip_ocr import verify_medicine_strip
from app.services.dialog_manager import handle_parent_utterance
from app.services.digest_service import build_evening_digest
from app.services.drift_service import recompute_parent_drift
from app.services.linucb_scheduler import run_bandit_replay_simulation


def _make_sine_wav_b64(duration_s: float = 2.0, freq_hz: float = 165.0, sample_rate: int = 16000) -> str:
    t = np.linspace(0.0, duration_s, int(sample_rate * duration_s), endpoint=False)
    sig = 0.25 * np.sin(2.0 * np.pi * freq_hz * t) + 0.04 * np.sin(2.0 * np.pi * 2.0 * freq_hz * t)
    pcm = (np.clip(sig, -1.0, 1.0) * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _make_strip_image_b64(blurred: bool = False) -> str:
    img = Image.new("RGB", (360, 120), color=(245, 245, 240))
    draw = ImageDraw.Draw(img)
    draw.rectangle([16, 16, 344, 104], outline=(20, 40, 80), width=3)
    draw.text((28, 34), "Amlodipine Tablets IP 5 mg", fill=(15, 20, 30))
    draw.text((28, 66), "EXP Mar 2027", fill=(40, 40, 40))
    if blurred:
        img = img.filter(ImageFilter.GaussianBlur(radius=4.5))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def main() -> None:
    db = init_database(":memory:")
    cfg = get_config()

    # 1. U3 Circadian LinUCB 50-parent x 30-day replay (1,500 simulated call decisions)
    t0 = time.perf_counter()
    replay = run_bandit_replay_simulation(num_parents=50, days=30)
    bandit_ms = (time.perf_counter() - t0) * 1000.0

    # 2. U2 Deterministic Strip OCR & Safety Gate (10 adversarial cases + real Pillow Laplacian image checks)
    sharp_img_b64 = _make_strip_image_b64(blurred=False)
    blur_img_b64 = _make_strip_image_b64(blurred=True)
    ocr_cases = [
        ("Amlodipine Tablets IP 5 mg EXP Mar 2027", 180.0, 0.02, None, "verified_match"),
        ("Metformin Tablets IP 500 mg EXP Aug 2028", 190.0, 0.01, None, "verified_match"),
        ("Amlodipine Tablets IP 5 mg EXP Mar 2027", 0.0, 0.0, sharp_img_b64, "verified_match"),
        ("Amlodipine Tablets IP 5 mg EXP Mar 2027", 0.0, 0.0, blur_img_b64, "retake_blur_image"),
        ("Amlodipine Tablets IP 10 mg EXP Mar 2027", 180.0, 0.02, None, "strength_mismatch"),
        ("Metformin 500 mg EXP Jan 2024", 180.0, 0.02, None, "expired_strip"),
        ("Amlodipine Tablets IP 5 mg EXP Mar 2027", 35.0, 0.02, None, "retake_blur"),
        ("Amlodipine Tablets IP 5 mg EXP Mar 2027", 180.0, 0.45, None, "retake_glare"),
        ("Amlo 5 mg EXP Dec 2027", 180.0, 0.02, None, "ambiguous_drug"),
        ("Telmisartan 40 mg EXP Nov 2027", 185.0, 0.02, None, "unscheduled_drug"),
    ]
    t0 = time.perf_counter()
    ocr_results = []
    silent_wrong_matches = 0
    expected_safe_blocks = 0
    actual_safe_blocks = 0
    verified_correct = 0
    for text, blur, glare, img_b64, label in ocr_cases:
        res = verify_medicine_strip(
            db,
            "parent_maa_01",
            ocr_text=text,
            blur_score=blur,
            glare_fraction=glare,
            image_base64=img_b64,
        )
        status = res["status"]
        ocr_results.append({"case": label, "status": status})
        if label == "verified_match":
            if status == "verified_match":
                verified_correct += 1
        else:
            expected_safe_blocks += 1
            if status != "verified_match":
                actual_safe_blocks += 1
            else:
                silent_wrong_matches += 1
    ocr_avg_ms = ((time.perf_counter() - t0) * 1000.0) / len(ocr_cases)

    # 3. U5 PyTorch DS-CNN KWS (11,642 params) on distress vs everyday Hinglish phrases
    kws_meta = get_kws_model_summary()
    distress_phrases = [
        "bachao",
        "gir gaya",
        "gir gayi",
        "seene mein dard",
        "saans nahi aa rahi",
        "madad karo",
        "chakkar aa raha",
        "uth nahi paa raha",
    ]
    benign_phrases = [
        "Namaste Maa aaj chai pi",
        "Subah mandir gaye the",
        "Dawai le li hai maine",
        "Aaj mausam thanda hai",
        "Raat ko neend acchi aayi",
        "Shaam ko walk par jayenge",
        "Parivaar ko pyaar bhejna",
        "Khichdi aur dal khayi",
    ]
    t0 = time.perf_counter()
    tp = sum(1 for p in distress_phrases if spot_distress_keyword(p)["hit"])
    fp = sum(1 for p in benign_phrases if spot_distress_keyword(p)["hit"])
    kws_avg_ms = ((time.perf_counter() - t0) * 1000.0) / (len(distress_phrases) + len(benign_phrases))

    # 4. U4 Digest Privacy Filter ("ye mat batana" hold-back leaks)
    secrets = ["pension_pin_4821", "bank_locker_secret", "padosi_jhagda_private"]
    for tok in secrets:
        handle_parent_utterance(db, "parent_maa_01", utterance=f"{tok} kisi ko mat batana", config=cfg)
    digest = build_evening_digest(db, "parent_maa_01", cfg)
    digest_text = str(digest.get("text", ""))
    privacy_leaks = sum(1 for tok in secrets if tok in digest_text)

    # 5. End-to-End Voice Turn + 16kHz PCM WAV Acoustic Extraction CPU Latency + U1 Drift
    wav_b64 = _make_sine_wav_b64()
    wav_bytes = base64.b64decode(wav_b64)
    t0 = time.perf_counter()
    wav_feats = extract_wav_acoustics(wav_bytes)
    wav_ms = (time.perf_counter() - t0) * 1000.0

    turn_latencies = []
    for _ in range(10):
        t0 = time.perf_counter()
        handle_parent_utterance(
            db,
            "parent_maa_01",
            utterance="Aaj subah chai pi aur thoda walk kiya",
            audio_base64=wav_b64,
            config=cfg,
        )
        turn_latencies.append((time.perf_counter() - t0) * 1000.0)
    drift = recompute_parent_drift(db, "parent_maa_01")

    report = {
        "u3_linucb_replay": {
            "simulatedParents": replay["numParents"],
            "days": replay["days"],
            "totalCallDecisions": replay["numParents"] * replay["days"],
            "linucbMeanReward": replay["linucbMeanReward"],
            "fixedEveningMeanReward": replay["fixedEveningMeanReward"],
            "randomMeanReward": replay["randomMeanReward"],
            "improvementVsFixedPct": replay["improvementVsFixedPct"],
            "runtimeMs": round(bandit_ms, 2),
        },
        "u2_strip_ocr_gate": {
            "casesTested": len(ocr_cases),
            "verifiedMatches": f"{verified_correct}/3",
            "adversarialBlocked": f"{actual_safe_blocks}/{expected_safe_blocks}",
            "silentWrongMatches": silent_wrong_matches,
            "avgLatencyMs": round(ocr_avg_ms, 3),
            "details": ocr_results,
        },
        "u5_pytorch_kws": {
            "architecture": kws_meta["architecture"],
            "parameters": kws_meta["parameters"],
            "distressRecall": f"{tp}/{len(distress_phrases)}",
            "benignFalsePositives": f"{fp}/{len(benign_phrases)}",
            "avgLatencyMs": round(kws_avg_ms, 3),
        },
        "u4_digest_privacy": {
            "holdBackTokensTested": len(secrets),
            "privacyLeaks": privacy_leaks,
            "heldBackCountReported": digest.get("heldBackCount", 0),
        },
        "u1_and_e2e_cpu_latency": {
            "wavAcousticExtractionMs": round(wav_ms, 3),
            "wavF0MeanHz": round(float(wav_feats.get("f0_mean", 0.0)), 2),
            "voiceTurnP50Ms": round(float(np.percentile(turn_latencies, 50)), 2),
            "voiceTurnP95Ms": round(float(np.percentile(turn_latencies, 95)), 2),
            "driftStatus": drift.get("status"),
        },
    }
    print(json.dumps(report, indent=2))
    db.close()


if __name__ == "__main__":
    main()
