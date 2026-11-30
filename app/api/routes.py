"""Modular API route definitions registered on ApiRouter."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import uuid
from datetime import datetime, timezone

from app.api.openapi import build_openapi_spec, render_api_docs_html
from app.api.router import ApiError, ApiResponse, ApiRouter, RequestContext, json_response
from app.api.schemas import (
    BestTimeUpdateRequest,
    ConsentUpdateRequest,
    CreateApiKeyRequest,
    DemoLoginRequest,
    DigestGenerateRequest,
    EscalationAdvanceRequest,
    EscalationTriggerRequest,
    FaceAuthRequest,
    ParentCreateRequest,
    ParentUpdateRequest,
    ReplaySimulationRequest,
    ScheduleCreateRequest,
    ServiceKeysUpdateRequest,
    SimulateCallRequest,
    StripOcrRequest,
    StripVerifyRequest,
    TtsSynthesizeRequest,
    UtteranceRequest,
    WebAuthnLoginOptionsRequest,
    WebAuthnLoginVerifyRequest,
    WebAuthnRegisterOptionsRequest,
    WebAuthnRegisterVerifyRequest,
    WhatsAppReplyRequest,
)
from app.config import AppConfig
from app.db.database import reset_and_reseed_database
from app.ml.keyword_spotter import get_kws_model_summary, spot_distress_keyword
from app.ml.strip_ocr import extract_strip_text_from_base64, search_drug_lexicon, verify_medicine_strip
from app.services.auth_service import (
    begin_webauthn_login,
    begin_webauthn_register,
    create_demo_session,
    enroll_face_profile,
    finish_webauthn_login,
    finish_webauthn_register,
    get_auth_status,
    logout_session,
    verify_face_login,
)
from app.services.dialog_manager import handle_parent_utterance
from app.services.digest_service import build_evening_digest, handle_family_reply
from app.services.drift_service import recompute_parent_drift, record_call_features
from app.services.escalation_machine import advance_escalation, trigger_distress_confirmation
from app.services.linucb_scheduler import (
    block_slot,
    build_context_vector,
    run_bandit_replay_simulation,
    select_social_slot,
    set_family_slot_override,
    unblock_slot,
    update_linucb,
)
from app.services.settings_service import (
    create_api_key,
    get_effective_config,
    get_masked_service_keys,
    list_api_keys,
    revoke_api_key,
    save_service_keys,
    verify_api_key,
)
from app.services.tts_service import synthesize_hindi_speech
from app.utils.guardrails import GUARDRAILS_CATALOG

DEFAULT_PARENT_ID = "parent_maa_01"


def _get_latest_consents(db: sqlite3.Connection, parent_id: str) -> dict[str, dict]:
    result = {}
    for scope in ("call_features", "digest", "keyword_listening"):
        row = db.execute(
            "SELECT granted, script_version FROM consents WHERE parent_id = ? AND scope = ? ORDER BY granted_at DESC LIMIT 1",
            (parent_id, scope),
        ).fetchone()
        result[scope] = (
            {"granted": bool(row["granted"]), "scriptVersion": row["script_version"]}
            if row
            else {"granted": True, "scriptVersion": "v1.0-hinglish"}
        )
    return result


def build_state_snapshot(db: sqlite3.Connection, config: AppConfig, parent_id: str = DEFAULT_PARENT_ID) -> dict:
    parent = db.execute("SELECT * FROM parents WHERE parent_id = ?", (parent_id,)).fetchone()
    if not parent:
        raise ApiError(404, "parent_not_found", f"Parent '{parent_id}' not found")
    family = [dict(r) for r in db.execute("SELECT * FROM family_members WHERE parent_id = ? ORDER BY priority ASC", (parent_id,)).fetchall()]
    meds = [dict(r) for r in db.execute("SELECT * FROM medicine_schedule WHERE parent_id = ? AND active = 1 ORDER BY item_id ASC", (parent_id,)).fetchall()]
    checks = [dict(r) for r in db.execute("SELECT * FROM strip_checks WHERE parent_id = ? ORDER BY ts DESC LIMIT 8", (parent_id,)).fetchall()]
    escalations = [dict(r) for r in db.execute("SELECT * FROM escalations WHERE parent_id = ? ORDER BY ts DESC LIMIT 6", (parent_id,)).fetchall()]
    events = [dict(r) for r in db.execute("SELECT * FROM events WHERE parent_id = ? ORDER BY ts DESC LIMIT 25", (parent_id,)).fetchall()]
    latest_digest = db.execute("SELECT * FROM digests WHERE parent_id = ? ORDER BY rowid DESC LIMIT 1", (parent_id,)).fetchone()

    for esc in escalations:
        esc["stateLog"] = json.loads(esc.get("state_log_json") or "[]")
    for evt in events:
        evt["payload"] = json.loads(evt.get("payload_json") or "{}")

    return {
        "parent": dict(parent),
        "family": family,
        "consents": _get_latest_consents(db, parent_id),
        "medicineSchedule": meds,
        "driftReport": recompute_parent_drift(db, parent_id),
        "banditPlan": select_social_slot(db, parent_id),
        "recentStripChecks": checks,
        "recentEscalations": escalations,
        "recentEvents": events,
        "latestDigest": dict(latest_digest) if latest_digest else None,
        "integrations": get_effective_config(db, config).integrations_dict(),
        "mlRuntime": {
            "pythonVersion": sys.version.split()[0],
            "inVirtualEnv": sys.prefix != getattr(sys, "base_prefix", sys.prefix),
            "requireAuth": config.require_auth,
            "kwsModel": get_kws_model_summary(),
            "driftModels": ["per-speaker z-score + CUSUM", "sklearn.Ridge (affect side-channel)", "sklearn.IsolationForest"],
            "ocrPipeline": ["Pillow + NumPy 2D Laplacian", "Regex Parser", "Levenshtein Lexicon"],
            "schedulerModel": "NumPy Disjoint LinUCB (4 arms)",
        },
        "guardrails": GUARDRAILS_CATALOG,
    }


def build_api_router(db: sqlite3.Connection, config: AppConfig, jobs_worker=None) -> ApiRouter:
    _PUBLIC_PREFIXES = (
        "/api/health",
        "/api/openapi.json",
        "/api/docs",
        "/api/auth/",
        "/voice/incoming",
        "/api/voice/incoming",
        "/webhooks/whatsapp",
    )

    def _auth_guard(ctx: RequestContext) -> None:
        if not config.require_auth:
            return
        if any(ctx.path == p or ctx.path.startswith(p) for p in _PUBLIC_PREFIXES):
            return
        api_key_header = ctx.headers.get("x-api-key", "")
        if api_key_header and verify_api_key(db, api_key_header):
            return
        auth_header = ctx.headers.get("authorization", "")
        token = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else ctx.query.get("token", [""])[0]
        status = get_auth_status(db, token or None)
        if not status.get("authenticated"):
            raise ApiError(401, "unauthorized", "Valid Bearer token or X-API-Key header required (REQUIRE_AUTH=true)")

    router = ApiRouter(before_dispatch=_auth_guard)

    # --- System & Docs ---
    @router.get("/api/health")
    def health(_ctx: RequestContext) -> ApiResponse:
        eff = get_effective_config(db, config)
        return json_response(
            200,
            {
                "ok": True,
                "service": "akelasaathi",
                "runtime": f"python-{sys.version.split()[0]}",
                "inVirtualEnv": sys.prefix != getattr(sys, "base_prefix", sys.prefix),
                "keysRequired": False,
                "requireAuth": config.require_auth,
                "integrations": eff.integrations_dict(),
                "kwsModel": get_kws_model_summary(),
                "guardrailsActive": len(GUARDRAILS_CATALOG),
            },
        )

    @router.get("/api/settings/keys")
    def get_service_keys(_ctx: RequestContext) -> ApiResponse:
        return json_response(200, get_masked_service_keys(db, config))

    @router.put("/api/settings/keys")
    def put_service_keys(ctx: RequestContext) -> ApiResponse:
        req: ServiceKeysUpdateRequest = ctx.validate(ServiceKeysUpdateRequest)  # type: ignore[assignment]
        updates = req.model_dump(exclude_unset=True)
        return json_response(200, save_service_keys(db, updates, config))

    @router.get("/api/keys")
    def get_platform_keys(_ctx: RequestContext) -> ApiResponse:
        return json_response(200, {"keys": list_api_keys(db)})

    @router.post("/api/keys")
    def post_platform_key(ctx: RequestContext) -> ApiResponse:
        req: CreateApiKeyRequest = ctx.validate(CreateApiKeyRequest)  # type: ignore[assignment]
        return json_response(201, create_api_key(db, name=req.name, scopes=req.scopes))

    @router.delete("/api/keys/{key_id}")
    def delete_platform_key(ctx: RequestContext) -> ApiResponse:
        revoked = revoke_api_key(db, ctx.params["key_id"])
        if not revoked:
            raise ApiError(404, "not_found", "API key not found")
        return json_response(200, {"revoked": True, "keys": list_api_keys(db)})

    @router.get("/api/jobs/status")
    def jobs_status(_ctx: RequestContext) -> ApiResponse:
        if jobs_worker is not None:
            return json_response(200, jobs_worker.status())
        return json_response(
            200,
            {
                "workerRunning": False,
                "intervalSeconds": 3600,
                "digestHourLocal": config.digest_hour_local,
                "timezone": config.timezone,
                "lastRun": None,
            },
        )

    @router.post("/api/jobs/run")
    def jobs_run(_ctx: RequestContext) -> ApiResponse:
        if jobs_worker is not None:
            return json_response(200, jobs_worker.run_now())
        from app.services.scheduler_worker import run_scheduled_jobs_once
        return json_response(200, run_scheduled_jobs_once(db, config))

    @router.get("/api/openapi.json")
    def openapi_json(_ctx: RequestContext) -> ApiResponse:
        return json_response(200, build_openapi_spec(config.public_base_url))

    @router.get("/api/docs")
    def api_docs(_ctx: RequestContext) -> ApiResponse:
        return ApiResponse(200, "text/html; charset=utf-8", render_api_docs_html().encode("utf-8"))

    @router.get("/api/state")
    def get_state(ctx: RequestContext) -> ApiResponse:
        parent_id = ctx.query.get("parentId", [DEFAULT_PARENT_ID])[0]
        return json_response(200, build_state_snapshot(db, config, parent_id))

    @router.post("/api/demo/reset")
    def demo_reset(_ctx: RequestContext) -> ApiResponse:
        reset_and_reseed_database(db)
        return json_response(200, build_state_snapshot(db, config, DEFAULT_PARENT_ID))

    # --- Parents & Events ---
    @router.get("/api/parents")
    def list_parents(_ctx: RequestContext) -> ApiResponse:
        rows = [dict(r) for r in db.execute("SELECT * FROM parents ORDER BY created_at ASC").fetchall()]
        return json_response(200, {"parents": rows})

    @router.post("/api/parents")
    def create_parent(ctx: RequestContext) -> ApiResponse:
        req: ParentCreateRequest = ctx.validate(ParentCreateRequest)  # type: ignore[assignment]
        parent_id = f"parent_{uuid.uuid4().hex[:8]}"
        now = datetime.now(timezone.utc).isoformat()
        clean_salutation = (req.salutation or "").strip() or ("Papa" if req.gender == "male" else "Maa")
        db.execute(
            """
            INSERT INTO parents (
                parent_id, name, city, phone, language, gender, salutation, preferred_override_slot, created_at, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, 'active')
            """,
            (parent_id, req.name.strip(), req.city.strip(), req.phone.strip(), req.language, req.gender, clean_salutation, now),
        )
        db.execute(
            "INSERT INTO family_members (family_id, parent_id, name, phone, whatsapp_opt_in, language, role, priority) VALUES (?, ?, 'Family Caregiver', '+919811112233', 1, 'hinglish', 'child', 1)",
            (f"fam_{uuid.uuid4().hex[:8]}", parent_id),
        )
        for idx, scope in enumerate(("call_features", "digest", "keyword_listening"), start=1):
            db.execute(
                "INSERT INTO consents (consent_id, parent_id, scope, granted, granted_at, withdrawn_at, script_version) VALUES (?, ?, ?, 1, ?, NULL, 'api-create')",
                (f"con_{uuid.uuid4().hex[:8]}_{idx}", parent_id, scope, now),
            )
        db.commit()
        row = dict(db.execute("SELECT * FROM parents WHERE parent_id = ?", (parent_id,)).fetchone())
        return json_response(201, {"parent": row})

    def _update_parent_profile(ctx: RequestContext) -> ApiResponse:
        parent_id = ctx.params["parent_id"]
        existing = db.execute("SELECT * FROM parents WHERE parent_id = ?", (parent_id,)).fetchone()
        if not existing:
            raise ApiError(404, "parent_not_found", f"Parent '{parent_id}' not found")
        req: ParentUpdateRequest = ctx.validate(ParentUpdateRequest)  # type: ignore[assignment]
        next_name = req.name.strip() if req.name is not None else existing["name"]
        next_city = req.city.strip() if req.city is not None else existing["city"]
        next_phone = req.phone.strip() if req.phone is not None else existing["phone"]
        next_gender = req.gender if req.gender is not None else (existing["gender"] or "female")
        if req.salutation is not None and req.salutation.strip():
            next_salutation = req.salutation.strip()
        elif req.gender is not None and existing["salutation"] in ("Maa", "Papa"):
            next_salutation = "Papa" if next_gender == "male" else "Maa"
        else:
            next_salutation = existing["salutation"] or ("Papa" if next_gender == "male" else "Maa")

        db.execute(
            "UPDATE parents SET name = ?, city = ?, phone = ?, gender = ?, salutation = ? WHERE parent_id = ?",
            (next_name, next_city, next_phone, next_gender, next_salutation, parent_id),
        )
        db.commit()
        row = dict(db.execute("SELECT * FROM parents WHERE parent_id = ?", (parent_id,)).fetchone())
        return json_response(200, {"parent": row})

    @router.patch("/api/parents/{parent_id}")
    def patch_parent(ctx: RequestContext) -> ApiResponse:
        return _update_parent_profile(ctx)

    @router.put("/api/parents/{parent_id}")
    def put_parent(ctx: RequestContext) -> ApiResponse:
        return _update_parent_profile(ctx)

    @router.get("/api/events")
    def list_events(ctx: RequestContext) -> ApiResponse:
        parent_id = ctx.query.get("parentId", [DEFAULT_PARENT_ID])[0]
        limit = min(100, max(1, int(ctx.query.get("limit", ["50"])[0])))
        rows = [
            dict(r)
            for r in db.execute("SELECT * FROM events WHERE parent_id = ? ORDER BY ts DESC LIMIT ?", (parent_id, limit)).fetchall()
        ]
        for r in rows:
            r["payload"] = json.loads(r.get("payload_json") or "{}")
        return json_response(200, {"events": rows})

    # --- Auth & Biometrics ---
    @router.get("/api/auth/status")
    def auth_status(ctx: RequestContext) -> ApiResponse:
        token = ctx.query.get("token", [None])[0]
        return json_response(200, get_auth_status(db, token))

    @router.post("/api/auth/webauthn/register-options")
    def webauthn_reg_opts(ctx: RequestContext) -> ApiResponse:
        req: WebAuthnRegisterOptionsRequest = ctx.validate(WebAuthnRegisterOptionsRequest)  # type: ignore[assignment]
        return json_response(200, begin_webauthn_register(db, user_id=req.userId, display_name=req.displayName, rp_id=req.rpId))

    @router.post("/api/auth/webauthn/register-verify")
    def webauthn_reg_verify(ctx: RequestContext) -> ApiResponse:
        req: WebAuthnRegisterVerifyRequest = ctx.validate(WebAuthnRegisterVerifyRequest)  # type: ignore[assignment]
        cred_id = req.id or req.credentialId
        if not cred_id:
            raise ApiError(422, "validation_error", "Credential id is required")
        return json_response(
            200,
            finish_webauthn_register(
                db,
                credential_id=cred_id,
                client_data_b64=req.clientDataJSON,
                attestation_obj_b64=req.attestationObject,
                transports=req.transports,
                display_name=req.displayName,
            ),
        )

    @router.post("/api/auth/webauthn/login-options")
    def webauthn_login_opts(ctx: RequestContext) -> ApiResponse:
        req: WebAuthnLoginOptionsRequest = ctx.validate(WebAuthnLoginOptionsRequest)  # type: ignore[assignment]
        return json_response(200, begin_webauthn_login(db, rp_id=req.rpId))

    @router.post("/api/auth/webauthn/login-verify")
    def webauthn_login_verify(ctx: RequestContext) -> ApiResponse:
        req: WebAuthnLoginVerifyRequest = ctx.validate(WebAuthnLoginVerifyRequest)  # type: ignore[assignment]
        cred_id = req.id or req.credentialId
        if not cred_id:
            raise ApiError(422, "validation_error", "Credential id is required")
        return json_response(200, finish_webauthn_login(db, credential_id=cred_id, client_data_b64=req.clientDataJSON))

    @router.post("/api/auth/face/enroll")
    def face_enroll(ctx: RequestContext) -> ApiResponse:
        req: FaceAuthRequest = ctx.validate(FaceAuthRequest)  # type: ignore[assignment]
        return json_response(200, enroll_face_profile(db, image_b64=req.imageBase64, user_id=req.userId, display_name=req.displayName))

    @router.post("/api/auth/face/verify")
    def face_verify(ctx: RequestContext) -> ApiResponse:
        req: FaceAuthRequest = ctx.validate(FaceAuthRequest)  # type: ignore[assignment]
        res = verify_face_login(db, image_b64=req.imageBase64)
        return json_response(200 if res.get("verified") else 401, res)

    @router.post("/api/auth/demo-login")
    def demo_login(ctx: RequestContext) -> ApiResponse:
        req: DemoLoginRequest = ctx.validate(DemoLoginRequest)  # type: ignore[assignment]
        return json_response(200, {"session": create_demo_session(db, user_id=req.userId, display_name=req.displayName)})

    @router.post("/api/auth/logout")
    def auth_logout(ctx: RequestContext) -> ApiResponse:
        body = ctx.json()
        logout_session(db, body.get("token"))
        return json_response(200, {"loggedOut": True})

    # --- Voice & Telephony ---
    @router.post("/api/voice/utterance")
    def voice_utterance(ctx: RequestContext) -> ApiResponse:
        req: UtteranceRequest = ctx.validate(UtteranceRequest)  # type: ignore[assignment]
        return json_response(
            200,
            handle_parent_utterance(
                db,
                req.parentId,
                utterance=req.utterance,
                slot=req.slot,
                duration_seconds=req.durationSeconds,
                audio_base64=req.audioBase64,
                config=get_effective_config(db, config),
            ),
        )

    @router.post("/api/voice/tts")
    def voice_tts(ctx: RequestContext) -> ApiResponse:
        req: TtsSynthesizeRequest = ctx.validate(TtsSynthesizeRequest)  # type: ignore[assignment]
        return json_response(
            200,
            synthesize_hindi_speech(
                req.text,
                get_effective_config(db, config),
                gender=req.gender,
                speaker=req.speaker,
                pace=req.pace,
            ),
        )

    def _twiml_response(_ctx: RequestContext) -> ApiResponse:
        ws_url = config.public_base_url.replace("http", "ws", 1) + "/voice/stream"
        twiml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            "<Response>\n"
            '  <Say language="hi-IN">Namaste, main AkelaSaathi hoon. Aap kaise hain?</Say>\n'
            f'  <Connect><Stream url="{ws_url}" /></Connect>\n'
            "</Response>"
        )
        return ApiResponse(200, "application/xml; charset=utf-8", twiml.encode("utf-8"))

    router.add("POST", "/voice/incoming", _twiml_response)
    router.add("POST", "/api/voice/incoming", _twiml_response)

    # --- U1 Drift ---
    @router.post("/api/drift/simulate-call")
    def simulate_call(ctx: RequestContext) -> ApiResponse:
        req: SimulateCallRequest = ctx.validate(SimulateCallRequest)  # type: ignore[assignment]
        res = record_call_features(
            db,
            req.parentId,
            slot=req.slot,
            duration_seconds=req.durationSeconds,
            voiced_seconds=req.voicedSeconds,
            snr_db=req.snrDb,
            clipping_ratio=req.clippingRatio,
            transcript=req.transcript,
            affect_mode=req.affectMode,
        )
        return json_response(200, res)

    @router.get("/api/family/{parent_id}/trend")
    def family_trend(ctx: RequestContext) -> ApiResponse:
        return json_response(200, recompute_parent_drift(db, ctx.params["parent_id"]))

    # --- U2 Strip OCR ---
    @router.post("/api/strip/ocr")
    def strip_ocr(ctx: RequestContext) -> ApiResponse:
        req: StripOcrRequest = ctx.validate(StripOcrRequest)  # type: ignore[assignment]
        effective = get_effective_config(db, config)
        return json_response(
            200,
            extract_strip_text_from_base64(req.imageBase64, gemini_api_key=effective.gemini.secret),
        )

    @router.post("/api/strip/verify")
    def strip_verify(ctx: RequestContext) -> ApiResponse:
        req: StripVerifyRequest = ctx.validate(StripVerifyRequest)  # type: ignore[assignment]
        effective = get_effective_config(db, config)
        return json_response(
            200,
            verify_medicine_strip(
                db,
                req.parentId,
                ocr_text=req.ocrText,
                blur_score=req.blurScore,
                glare_fraction=req.glareFraction,
                retakes=req.retakes,
                image_base64=req.imageBase64,
                gemini_api_key=effective.gemini.secret,
            ),
        )

    @router.get("/api/strip/history")
    def strip_history(ctx: RequestContext) -> ApiResponse:
        parent_id = ctx.query.get("parentId", [DEFAULT_PARENT_ID])[0]
        rows = [dict(r) for r in db.execute("SELECT * FROM strip_checks WHERE parent_id = ? ORDER BY ts DESC LIMIT 20", (parent_id,)).fetchall()]
        return json_response(200, {"checks": rows})

    @router.get("/api/lexicon/search")
    def lexicon_search(ctx: RequestContext) -> ApiResponse:
        q = ctx.query.get("q", [""])[0]
        return json_response(200, {"items": search_drug_lexicon(db, q)})

    # --- U3 LinUCB & Medicine Schedule ---
    @router.get("/api/family/{parent_id}/best-time")
    def get_best_time(ctx: RequestContext) -> ApiResponse:
        return json_response(200, select_social_slot(db, ctx.params["parent_id"]))

    @router.put("/api/family/{parent_id}/best-time")
    def update_best_time(ctx: RequestContext) -> ApiResponse:
        parent_id = ctx.params["parent_id"]
        raw = ctx.json()
        req: BestTimeUpdateRequest = ctx.validate(BestTimeUpdateRequest)  # type: ignore[assignment]
        if "overrideSlot" in raw:
            set_family_slot_override(db, parent_id, req.overrideSlot)
        if req.blockSlot:
            block_slot(db, parent_id, req.blockSlot, req.reason)
        if req.unblockSlot:
            unblock_slot(db, parent_id, req.unblockSlot)
        if req.logRewardSlot and req.reward is not None:
            update_linucb(db, parent_id, req.logRewardSlot, build_context_vector(), req.reward, True)
        return json_response(200, select_social_slot(db, parent_id))

    @router.post("/api/scheduler/replay")
    def scheduler_replay(ctx: RequestContext) -> ApiResponse:
        req: ReplaySimulationRequest = ctx.validate(ReplaySimulationRequest)  # type: ignore[assignment]
        return json_response(200, run_bandit_replay_simulation(num_parents=req.numParents, days=req.days))

    @router.post("/api/family/{parent_id}/schedule")
    def create_schedule(ctx: RequestContext) -> ApiResponse:
        parent_id = ctx.params["parent_id"]
        req: ScheduleCreateRequest = ctx.validate(ScheduleCreateRequest)  # type: ignore[assignment]
        item_id = f"med_{uuid.uuid4().hex[:8]}"
        time_str = req.timeOfDay if "Fixed" in req.timeOfDay else f"{req.timeOfDay} (Fixed)"
        db.execute(
            "INSERT INTO medicine_schedule (item_id, parent_id, drug_name, strength_value, strength_unit, time_of_day, active) VALUES (?, ?, ?, ?, ?, ?, 1)",
            (item_id, parent_id, req.drugName.strip(), req.strengthValue, req.strengthUnit.strip(), time_str),
        )
        db.commit()
        schedule = [dict(r) for r in db.execute("SELECT * FROM medicine_schedule WHERE parent_id = ? AND active = 1", (parent_id,)).fetchall()]
        return json_response(201, {"itemId": item_id, "schedule": schedule})

    @router.delete("/api/family/{parent_id}/schedule/{item_id}")
    def delete_schedule(ctx: RequestContext) -> ApiResponse:
        db.execute("UPDATE medicine_schedule SET active = 0 WHERE parent_id = ? AND item_id = ?", (ctx.params["parent_id"], ctx.params["item_id"]))
        db.commit()
        schedule = [dict(r) for r in db.execute("SELECT * FROM medicine_schedule WHERE parent_id = ? AND active = 1", (ctx.params["parent_id"],)).fetchall()]
        return json_response(200, {"schedule": schedule})

    # --- U4 Digest & WhatsApp Webhooks ---
    @router.post("/api/digest/generate")
    def generate_digest(ctx: RequestContext) -> ApiResponse:
        req: DigestGenerateRequest = ctx.validate(DigestGenerateRequest)  # type: ignore[assignment]
        return json_response(200, build_evening_digest(db, req.parentId, get_effective_config(db, config)))

    @router.get("/api/digests")
    def list_digests(ctx: RequestContext) -> ApiResponse:
        parent_id = ctx.query.get("parentId", [DEFAULT_PARENT_ID])[0]
        rows = [dict(r) for r in db.execute("SELECT * FROM digests WHERE parent_id = ? ORDER BY rowid DESC LIMIT 15", (parent_id,)).fetchall()]
        return json_response(200, {"digests": rows})

    @router.get("/webhooks/whatsapp")
    def whatsapp_verify(ctx: RequestContext) -> ApiResponse:
        mode = ctx.query.get("hub.mode", [""])[0]
        token = ctx.query.get("hub.verify_token", [""])[0]
        challenge = ctx.query.get("hub.challenge", [""])[0]
        row = db.execute("SELECT setting_value FROM app_settings WHERE setting_key = 'WHATSAPP_VERIFY_TOKEN'").fetchone()
        expected = (row["setting_value"] if row else "") or os.environ.get("WHATSAPP_VERIFY_TOKEN", "")
        if mode == "subscribe" and expected and token == expected:
            return ApiResponse(200, "text/plain; charset=utf-8", challenge.encode("utf-8"))
        return json_response(403, {"error": "WhatsApp verify token mismatch or not configured", "code": "forbidden"})

    def _whatsapp_reply(ctx: RequestContext) -> ApiResponse:
        req: WhatsAppReplyRequest = ctx.validate(WhatsAppReplyRequest)  # type: ignore[assignment]
        return json_response(200, handle_family_reply(db, req.parentId, req.reply, get_effective_config(db, config)))

    router.add("POST", "/webhooks/whatsapp", _whatsapp_reply)
    router.add("POST", "/api/webhooks/whatsapp", _whatsapp_reply)

    # --- U5 Escalation & Consents ---
    def _esc_trigger(ctx: RequestContext) -> ApiResponse:
        req: EscalationTriggerRequest = ctx.validate(EscalationTriggerRequest)  # type: ignore[assignment]
        spot = spot_distress_keyword(req.phrase)
        kw = str(spot["keyword"]) if spot["hit"] else req.phrase
        score = float(spot["score"]) if spot["hit"] else 0.92
        return json_response(200, trigger_distress_confirmation(db, req.parentId, kw, score))

    router.add("POST", "/api/escalation/trigger", _esc_trigger)
    router.add("POST", "/api/escalation/test", _esc_trigger)

    @router.post("/api/escalation/advance")
    def esc_advance(ctx: RequestContext) -> ApiResponse:
        req: EscalationAdvanceRequest = ctx.validate(EscalationAdvanceRequest)  # type: ignore[assignment]
        return json_response(200, advance_escalation(db, req.escId, req.signal, get_effective_config(db, config)))

    @router.post("/api/consent")
    def update_consent(ctx: RequestContext) -> ApiResponse:
        req: ConsentUpdateRequest = ctx.validate(ConsentUpdateRequest)  # type: ignore[assignment]
        now = datetime.now(timezone.utc).isoformat()
        granted = 1 if req.granted else 0
        db.execute(
            "INSERT INTO consents (consent_id, parent_id, scope, granted, granted_at, withdrawn_at, script_version) VALUES (?, ?, ?, ?, ?, ?, 'ui-toggle')",
            (f"con_{uuid.uuid4().hex[:8]}", req.parentId, req.scope, granted, now, None if granted else now),
        )
        db.execute(
            "INSERT INTO events (event_id, parent_id, type, payload_json, ts, shareable) VALUES (?, ?, 'consent_change', ?, ?, 1)",
            (f"evt_{uuid.uuid4().hex[:8]}", req.parentId, json.dumps({"scope": req.scope, "granted": bool(granted)}), now),
        )
        db.commit()
        return json_response(200, {"consents": _get_latest_consents(db, req.parentId)})

    return router
