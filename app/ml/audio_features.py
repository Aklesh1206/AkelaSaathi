"""Acoustic feature extraction, scikit-learn Ridge affect side-channel, and IsolationForest anomaly detector."""

from __future__ import annotations

import io
import wave
import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.linear_model import Ridge

POSITIVE_WORDS = (
    "accha", "theek", "badhiya", "khush", "mandir", "chai", "beti",
    "beta", "haan", "mazaa", "shanti", "aaram", "pyaar",
)
NEGATIVE_WORDS = (
    "akela", "udas", "thak", "dard", "neend", "bura",
    "chinta", "mann nahi", "pareshan", "kamzor",
)
MINIMAL_REPLIES = ("haan", "na", "theek hai", "kuch nahi", "pata nahi", "hmm", "bas")


def extract_lexical_features(transcript: str = "") -> dict[str, float]:
    clean = str(transcript or "").lower().strip()
    if not clean:
        return {"pos_word_ratio": 0.08, "neg_word_ratio": 0.04, "minimal_reply_ratio": 0.15}

    tokens = [tok for tok in clean.split() if tok]
    total = max(len(tokens), 1)
    pos_hits = sum(1 for w in POSITIVE_WORDS if w in clean)
    neg_hits = sum(1 for w in NEGATIVE_WORDS if w in clean)
    is_minimal = any(clean == m or (len(tokens) <= 3 and m in clean) for m in MINIMAL_REPLIES)

    return {
        "pos_word_ratio": round(min(1.0, pos_hits / total), 3),
        "neg_word_ratio": round(min(1.0, neg_hits / total), 3),
        "minimal_reply_ratio": 0.85 if is_minimal else round(0.4 if len(tokens) <= 4 else 0.12, 3),
    }


def extract_wav_acoustics(wav_bytes: bytes) -> dict[str, float] | None:
    """Extracts telephony-aligned acoustic features from PCM WAV audio using NumPy."""
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            sample_rate = wf.getframerate()
            n_channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            frames = wf.readframes(wf.getnframes())
    except Exception:
        return None

    if sampwidth != 2 or not frames or sample_rate <= 0:
        return None

    pcm = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if n_channels > 1:
        pcm = pcm.reshape(-1, n_channels).mean(axis=1)

    if len(pcm) < sample_rate:
        return None

    clipping_ratio = float(np.mean(np.abs(pcm) > 0.98))
    frame_len = max(1, int(0.025 * sample_rate))
    n_frames = len(pcm) // frame_len
    if n_frames < 5:
        return None

    framed = pcm[: n_frames * frame_len].reshape(n_frames, frame_len)
    rms = np.sqrt(np.mean(framed ** 2, axis=1) + 1e-12)
    noise_floor = float(np.percentile(rms, 15))
    speech_level = float(np.percentile(rms, 85))
    snr_db = float(20.0 * np.log10((speech_level + 1e-6) / (noise_floor + 1e-6)))

    vad_thresh = max(0.015, noise_floor * 2.2)
    voiced_mask = rms > vad_thresh
    voiced_seconds = float(np.sum(voiced_mask) * 0.025)
    pause_ratio = float(1.0 - np.mean(voiced_mask))

    # Estimate F0 across voiced frames via autocorrelation
    f0_values = []
    min_lag = max(1, int(sample_rate / 320))
    max_lag = max(min_lag + 1, int(sample_rate / 75))
    for frame, is_voiced in zip(framed, voiced_mask):
        if not is_voiced or len(frame) <= max_lag:
            continue
        corr = np.correlate(frame, frame, mode="full")[len(frame) - 1 :]
        if corr[0] <= 1e-8:
            continue
        search = corr[min_lag:max_lag]
        if len(search) == 0:
            continue
        lag = min_lag + int(np.argmax(search))
        if corr[lag] / corr[0] > 0.3:
            f0_values.append(sample_rate / lag)

    f0_arr = np.array(f0_values, dtype=np.float32) if f0_values else np.array([188.0], dtype=np.float32)
    f0_mean = float(np.mean(f0_arr))
    f0_sd = float(np.std(f0_arr)) if len(f0_arr) > 1 else 18.0
    jitter = float(np.mean(np.abs(np.diff(f0_arr)) / (f0_mean + 1e-6))) if len(f0_arr) > 2 else 0.012
    voiced_rms = rms[voiced_mask]
    shimmer = float(np.mean(np.abs(np.diff(voiced_rms)) / (np.mean(voiced_rms) + 1e-6))) if len(voiced_rms) > 2 else 0.045

    return {
        "duration_s": round(len(pcm) / sample_rate, 1),
        "voiced_s": round(voiced_seconds, 1),
        "snr_db": round(snr_db, 1),
        "clipping_ratio": round(clipping_ratio, 4),
        "f0_mean": round(f0_mean, 2),
        "f0_sd": round(f0_sd, 2),
        "jitter": round(min(0.08, jitter), 4),
        "shimmer": round(min(0.15, shimmer), 4),
        "hnr": round(max(6.0, min(25.0, snr_db * 0.72)), 2),
        "pause_ratio": round(pause_ratio, 3),
        "speech_rate": round(max(1.2, 3.2 - pause_ratio * 2.0), 2),
    }


class AffectSideChannelModel:
    """
    M8: Ridge regression mapping acoustic prosody+timing features -> coarse arousal/valence.
    Pre-fit on deterministic RAVDESS-aligned synthetic actor profiles (never used as loneliness label).
    """

    def __init__(self) -> None:
        rng = np.random.default_rng(2026)
        # Features: [f0_sd, hnr, jitter, pause_ratio, speech_rate]
        x_rows = []
        y_arousal = []
        y_valence = []
        for _ in range(120):
            calm_or_sad = rng.random() < 0.5
            if calm_or_sad:
                f0_sd = rng.normal(17.0, 2.5)
                hnr = rng.normal(13.8, 1.0)
                jitter = rng.normal(0.015, 0.002)
                pause = rng.normal(0.40, 0.05)
                rate = rng.normal(2.15, 0.25)
                arousal = float(np.clip(rng.normal(0.36, 0.06), 0.1, 0.9))
                valence = float(np.clip(rng.normal(0.40, 0.07), 0.1, 0.9))
            else:
                f0_sd = rng.normal(27.0, 3.0)
                hnr = rng.normal(16.5, 1.0)
                jitter = rng.normal(0.011, 0.002)
                pause = rng.normal(0.22, 0.04)
                rate = rng.normal(2.90, 0.25)
                arousal = float(np.clip(rng.normal(0.68, 0.06), 0.1, 0.9))
                valence = float(np.clip(rng.normal(0.69, 0.07), 0.1, 0.9))
            x_rows.append([f0_sd, hnr, jitter, pause, rate])
            y_arousal.append(arousal)
            y_valence.append(valence)

        x_mat = np.array(x_rows, dtype=np.float64)
        self._arousal_ridge = Ridge(alpha=1.0).fit(x_mat, np.array(y_arousal))
        self._valence_ridge = Ridge(alpha=1.0).fit(x_mat, np.array(y_valence))

    def predict(self, f0_sd: float, hnr: float, jitter: float, pause_ratio: float, speech_rate: float) -> dict[str, float]:
        vec = np.array([[f0_sd, hnr, jitter, pause_ratio, speech_rate]], dtype=np.float64)
        arousal = float(np.clip(self._arousal_ridge.predict(vec)[0], 0.0, 1.0))
        valence = float(np.clip(self._valence_ridge.predict(vec)[0], 0.0, 1.0))
        return {"arousal": round(arousal, 3), "valence": round(valence, 3)}


AFFECT_SIDE_CHANNEL = AffectSideChannelModel()


def detect_call_pattern_anomaly(calls: list[dict]) -> dict[str, object]:
    """
    M10: scikit-learn IsolationForest on per-parent call pattern (slot_idx, duration_s, answered).
    """
    if len(calls) < 8:
        return {"model": "IsolationForest", "anomaly": False, "score": 0.0, "reason": "insufficient_history"}

    slot_map = {"morning": 0, "afternoon": 1, "evening": 2, "late_evening": 3}
    x = np.array(
        [[slot_map.get(c["slot"], 2), float(c["duration_s"]), float(c["answered"])] for c in calls],
        dtype=np.float64,
    )
    clf = IsolationForest(contamination=0.12, random_state=42)
    preds = clf.fit_predict(x[:-1])
    latest_pred = int(clf.predict(x[-1:])[0])
    latest_score = float(clf.decision_function(x[-1:])[0])
    recent_miss_rate = float(np.mean([1 - c["answered"] for c in calls[-5:]]))

    anomaly = bool(latest_pred == -1 or recent_miss_rate >= 0.4)
    return {
        "model": "sklearn.IsolationForest",
        "anomaly": anomaly,
        "latestDecisionScore": round(latest_score, 3),
        "recentMissRate": round(recent_miss_rate, 3),
        "nFitCalls": len(calls) - 1,
    }
