"""Device Biometric (WebAuthn Fingerprint / Windows Hello) & Camera Face Verification Service."""

from __future__ import annotations

import base64
import io
import json
import secrets
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone

import numpy as np
from PIL import Image


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(val: str) -> bytes:
    pad = "=" * (-len(val) % 4)
    return base64.urlsafe_b64decode(val + pad)


def _issue_challenge(db: sqlite3.Connection, user_id: str, kind: str) -> str:
    challenge = _b64url_encode(secrets.token_bytes(32))
    expires = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()
    db.execute(
        "INSERT INTO auth_challenges (challenge, user_id, kind, expires_at) VALUES (?, ?, ?, ?)",
        (challenge, user_id, kind, expires),
    )
    db.commit()
    return challenge


def _consume_challenge(db: sqlite3.Connection, challenge: str, expected_kind: str) -> str | None:
    row = db.execute(
        "SELECT user_id, kind, expires_at FROM auth_challenges WHERE challenge = ?",
        (challenge,),
    ).fetchone()
    if not row or row["kind"] != expected_kind:
        return None
    db.execute("DELETE FROM auth_challenges WHERE challenge = ?", (challenge,))
    db.commit()
    if datetime.fromisoformat(row["expires_at"]) < datetime.now(timezone.utc):
        return None
    return str(row["user_id"])


def _create_session(db: sqlite3.Connection, user_id: str, display_name: str, method: str) -> dict[str, str]:
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires = now + timedelta(hours=12)
    db.execute(
        "INSERT INTO auth_sessions (token, user_id, display_name, method, created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?)",
        (token, user_id, display_name, method, now.isoformat(), expires.isoformat()),
    )
    db.commit()
    return {
        "token": token,
        "userId": user_id,
        "displayName": display_name,
        "method": method,
        "expiresAt": expires.isoformat(),
    }


def get_auth_status(db: sqlite3.Connection, token: str | None = None) -> dict[str, object]:
    creds = [
        dict(r)
        for r in db.execute(
            "SELECT credential_id, user_id, display_name, created_at FROM biometric_credentials ORDER BY created_at DESC"
        ).fetchall()
    ]
    faces = [
        dict(r)
        for r in db.execute(
            "SELECT profile_id, user_id, display_name, created_at FROM face_profiles ORDER BY created_at DESC"
        ).fetchall()
    ]

    session = None
    if token:
        row = db.execute(
            "SELECT token, user_id, display_name, method, created_at, expires_at FROM auth_sessions WHERE token = ?",
            (token,),
        ).fetchone()
        if row and datetime.fromisoformat(row["expires_at"]) > datetime.now(timezone.utc):
            session = {
                "token": row["token"],
                "userId": row["user_id"],
                "displayName": row["display_name"],
                "method": row["method"],
                "expiresAt": row["expires_at"],
            }

    return {
        "authenticated": session is not None,
        "session": session,
        "enrolledPasskeys": creds,
        "enrolledFaces": faces,
    }


def logout_session(db: sqlite3.Connection, token: str | None) -> None:
    if token:
        db.execute("DELETE FROM auth_sessions WHERE token = ?", (token,))
        db.commit()


def create_demo_session(db: sqlite3.Connection, user_id: str = "rohan_caregiver", display_name: str = "Rohan (Caregiver)") -> dict[str, str]:
    return _create_session(db, user_id, display_name, "caregiver_demo")


# --- WebAuthn Platform Biometric (Fingerprint / Windows Hello / Face ID) ---

def begin_webauthn_register(
    db: sqlite3.Connection,
    *,
    user_id: str = "rohan_caregiver",
    display_name: str = "Rohan (Caregiver)",
    rp_id: str = "localhost",
) -> dict[str, object]:
    challenge = _issue_challenge(db, user_id, "webauthn_register")
    existing = [
        {"type": "public-key", "id": r["credential_id"]}
        for r in db.execute("SELECT credential_id FROM biometric_credentials WHERE user_id = ?", (user_id,)).fetchall()
    ]
    return {
        "challenge": challenge,
        "rp": {"name": "AkelaSaathi Elder Care", "id": rp_id},
        "user": {
            "id": _b64url_encode(user_id.encode("utf-8")),
            "name": user_id,
            "displayName": display_name,
        },
        "pubKeyCredParams": [
            {"type": "public-key", "alg": -7},   # ES256
            {"type": "public-key", "alg": -257}, # RS256
        ],
        "authenticatorSelection": {
            "authenticatorAttachment": "platform",
            "userVerification": "required",
            "residentKey": "preferred",
        },
        "timeout": 60000,
        "attestation": "none",
        "excludeCredentials": existing,
    }


def finish_webauthn_register(
    db: sqlite3.Connection,
    *,
    credential_id: str,
    client_data_b64: str,
    attestation_obj_b64: str,
    transports: list[str] | None = None,
    display_name: str = "Rohan (Caregiver)",
) -> dict[str, object]:
    client_data = json.loads(_b64url_decode(client_data_b64).decode("utf-8"))
    if client_data.get("type") != "webauthn.create":
        raise ValueError("Invalid WebAuthn ceremony type")

    user_id = _consume_challenge(db, str(client_data.get("challenge") or ""), "webauthn_register")
    if not user_id:
        raise ValueError("WebAuthn challenge expired or invalid")

    now = datetime.now(timezone.utc).isoformat()
    db.execute(
        """
        INSERT INTO biometric_credentials (credential_id, user_id, display_name, attestation_obj_b64, transports_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(credential_id) DO UPDATE SET
            display_name = excluded.display_name,
            attestation_obj_b64 = excluded.attestation_obj_b64
        """,
        (credential_id, user_id, display_name, attestation_obj_b64, json.dumps(transports or ["internal"]), now),
    )
    db.commit()
    session = _create_session(db, user_id, display_name, "webauthn_device_biometric")
    return {"enrolled": True, "credentialId": credential_id, "session": session}


def begin_webauthn_login(db: sqlite3.Connection, rp_id: str = "localhost") -> dict[str, object]:
    creds = db.execute("SELECT credential_id FROM biometric_credentials").fetchall()
    if not creds:
        raise ValueError("No device fingerprint or passkey enrolled yet. Please enroll first.")
    challenge = _issue_challenge(db, "any", "webauthn_login")
    return {
        "challenge": challenge,
        "rpId": rp_id,
        "timeout": 60000,
        "userVerification": "required",
        "allowCredentials": [{"type": "public-key", "id": r["credential_id"]} for r in creds],
    }


def finish_webauthn_login(
    db: sqlite3.Connection,
    *,
    credential_id: str,
    client_data_b64: str,
) -> dict[str, object]:
    client_data = json.loads(_b64url_decode(client_data_b64).decode("utf-8"))
    if client_data.get("type") != "webauthn.get":
        raise ValueError("Invalid WebAuthn login type")

    ok = _consume_challenge(db, str(client_data.get("challenge") or ""), "webauthn_login")
    if not ok:
        raise ValueError("Login challenge expired or invalid")

    cred = db.execute(
        "SELECT user_id, display_name FROM biometric_credentials WHERE credential_id = ?",
        (credential_id,),
    ).fetchone()
    if not cred:
        raise ValueError("Biometric credential not recognized on this account")

    session = _create_session(db, cred["user_id"], cred["display_name"], "webauthn_device_biometric")
    return {"verified": True, "session": session}


# --- Camera Face Verification (Pillow + NumPy Center-Crop Descriptor & Cosine Similarity) ---

def extract_face_embedding(image_b64: str) -> tuple[np.ndarray, float]:
    """
    Computes an L2-normalized spatial + edge-gradient descriptor on the central face region
    using Pillow + NumPy, plus Laplacian texture variance to reject blank frames.
    """
    raw = image_b64.split(",", 1)[1] if "," in image_b64 else image_b64
    img_bytes = base64.b64decode(raw)
    img = Image.open(io.BytesIO(img_bytes)).convert("L")
    w, h = img.size
    if w < 32 or h < 32:
        raise ValueError("Captured image resolution is too low")

    # Center face ROI crop (middle 60% width x 70% height)
    left = int(w * 0.2)
    top = int(h * 0.12)
    right = int(w * 0.8)
    bottom = int(h * 0.82)
    roi = img.crop((left, top, right, bottom)).resize((24, 24))
    arr = np.asarray(roi, dtype=np.float32)

    # Check texture variance so blank/covered camera frames fail cleanly
    padded = np.pad(arr, 1, mode="edge")
    lap = 4.0 * padded[1:-1, 1:-1] - padded[:-2, 1:-1] - padded[2:, 1:-1] - padded[1:-1, :-2] - padded[1:-1, 2:]
    texture_var = float(np.var(lap))
    if texture_var < 8.0:
        raise ValueError("Face frame appears blank or covered — ensure good lighting and center your face")

    # Zero-mean lighting normalization + horizontal/vertical gradient features
    norm_arr = (arr - float(np.mean(arr))) / (float(np.std(arr)) + 1e-5)
    gx = np.diff(norm_arr, axis=1, prepend=norm_arr[:, :1])
    gy = np.diff(norm_arr, axis=0, prepend=norm_arr[:1, :])
    feat = np.concatenate([norm_arr.flatten(), gx.flatten() * 0.6, gy.flatten() * 0.6])
    norm = float(np.linalg.norm(feat)) + 1e-8
    return feat / norm, texture_var


def enroll_face_profile(
    db: sqlite3.Connection,
    *,
    image_b64: str,
    user_id: str = "rohan_caregiver",
    display_name: str = "Rohan (Caregiver)",
) -> dict[str, object]:
    emb, texture_var = extract_face_embedding(image_b64)
    profile_id = f"face_{uuid.uuid4().hex[:8]}"
    now = datetime.now(timezone.utc).isoformat()

    db.execute("DELETE FROM face_profiles WHERE user_id = ?", (user_id,))
    db.execute(
        "INSERT INTO face_profiles (profile_id, user_id, display_name, embedding_json, created_at) VALUES (?, ?, ?, ?, ?)",
        (profile_id, user_id, display_name, json.dumps(emb.tolist()), now),
    )
    db.commit()
    session = _create_session(db, user_id, display_name, "camera_face_verification")
    return {
        "enrolled": True,
        "profileId": profile_id,
        "textureScore": round(texture_var, 2),
        "session": session,
    }


def verify_face_login(
    db: sqlite3.Connection,
    *,
    image_b64: str,
    threshold: float = 0.72,
) -> dict[str, object]:
    profiles = db.execute("SELECT * FROM face_profiles").fetchall()
    if not profiles:
        raise ValueError("No face profile enrolled yet. Click 'Enroll Face' first.")

    probe, texture_var = extract_face_embedding(image_b64)
    best_profile = None
    best_sim = -1.0

    for prof in profiles:
        stored = np.array(json.loads(prof["embedding_json"]), dtype=np.float32)
        sim = float(np.dot(probe, stored))
        if sim > best_sim:
            best_sim = sim
            best_profile = prof

    if not best_profile or best_sim < threshold:
        return {
            "verified": False,
            "similarity": round(best_sim, 3),
            "threshold": threshold,
            "textureScore": round(texture_var, 2),
            "message": f"Face did not match enrolled profile (similarity {round(best_sim * 100, 1)}% < {round(threshold * 100)}%).",
        }

    session = _create_session(db, best_profile["user_id"], best_profile["display_name"], "camera_face_verification")
    return {
        "verified": True,
        "similarity": round(best_sim, 3),
        "threshold": threshold,
        "textureScore": round(texture_var, 2),
        "session": session,
    }
