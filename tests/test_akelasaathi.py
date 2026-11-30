from dataclasses import replace
import unittest
import base64
import io
import json
import math
import struct
import sys
import wave

from PIL import Image, ImageDraw

from app.config import get_config
from app.db.database import init_database
from app.main import dispatch_request
from app.ml.audio_features import AFFECT_SIDE_CHANNEL, detect_call_pattern_anomaly
from app.ml.keyword_spotter import get_kws_model_summary, spot_distress_keyword
from app.ml.strip_ocr import compute_image_quality_from_base64, parse_strip_text, verify_medicine_strip
from app.services.auth_service import (
    begin_webauthn_login,
    begin_webauthn_register,
    enroll_face_profile,
    finish_webauthn_login,
    finish_webauthn_register,
    verify_face_login,
)
from app.services.dialog_manager import handle_parent_utterance
from app.services.digest_service import build_evening_digest, handle_family_reply
from app.services.drift_service import evaluate_audio_quality, recompute_parent_drift, record_call_features
from app.services.escalation_machine import advance_escalation, trigger_distress_confirmation
from app.services.linucb_scheduler import block_slot, run_bandit_replay_simulation, select_social_slot, set_family_slot_override
from app.utils.guardrails import enforce_non_clinical_output


class AkelaSaathiTestSuite(unittest.TestCase):
    def test_zero_key_config_and_venv_runtime(self):
        cfg = get_config()
        self.assertGreater(cfg.port, 0)
        self.assertRegex(cfg.sarvam.status_message, r"Key not set|Connected")
        self.assertRegex(cfg.twilio.status_message, r"Key not set|Connected")
        self.assertRegex(cfg.whatsapp.status_message, r"Key not set|Connected")

    def test_guardrails_g1_g7_sanitization(self):
        clean, redacted = enforce_non_clinical_output("Maa is depressed and lonely. Emergency services were called.")
        self.assertTrue(redacted)
        self.assertNotRegex(clean, r"(?i)\bdepressed\b")
        self.assertNotRegex(clean, r"(?i)\blonely\b")
        self.assertRegex(clean, r"(?i)112 par phone kijiye")

    def test_u1_drift_quality_gate_ridge_and_isolation_forest(self):
        bad = evaluate_audio_quality(voiced_seconds=18, snr_db=20)
        self.assertFalse(bad["qualityOk"])

        pred = AFFECT_SIDE_CHANNEL.predict(26.0, 16.2, 0.011, 0.22, 2.85)
        self.assertTrue(0.0 <= pred["arousal"] <= 1.0)
        self.assertTrue(0.0 <= pred["valence"] <= 1.0)

        db = init_database(":memory:")
        db.execute(
            "INSERT INTO parents (parent_id, name, city, phone, language, created_at) VALUES ('p_new', 'Test', 'Jaipur', '+91000', 'hinglish', '2026-01-01')"
        )
        record_call_features(db, "p_new", duration_seconds=90, voiced_seconds=50, transcript="accha laga")
        report = recompute_parent_drift(db, "p_new")
        self.assertEqual(report["status"], "collecting")
        self.assertEqual(report["baselineCalls"], 1)

        seeded_report = recompute_parent_drift(db, "parent_maa_01")
        self.assertIn("latestAffectSideChannel", seeded_report)
        self.assertEqual(seeded_report["callPatternAnomaly"]["model"], "sklearn.IsolationForest")
        db.close()

    def test_u2_pillow_laplacian_and_deterministic_strip_checks(self):
        # Create crisp synthetic strip image -> check Pillow+NumPy Laplacian variance
        img = Image.new("RGB", (200, 80), color=(240, 240, 240))
        draw = ImageDraw.Draw(img)
        draw.text((15, 25), "Amlodipine 5 mg", fill=(10, 10, 10))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        q = compute_image_quality_from_base64(b64)
        self.assertGreater(q["blurScore"], 60.0)

        db = init_database(":memory:")
        valid = verify_medicine_strip(db, "parent_maa_01", ocr_text="Amlodipine Tablets IP 5 mg EXP Mar 2027", blur_score=180, glare_fraction=0.02)
        self.assertEqual(valid["status"], "verified_match")

        mismatch = verify_medicine_strip(db, "parent_maa_01", ocr_text="Amlodipine Tablets IP 10 mg EXP Mar 2027", blur_score=180, glare_fraction=0.02)
        self.assertEqual(mismatch["status"], "strength_mismatch")
        self.assertTrue(mismatch["offerFamilyCall"])

        expired = verify_medicine_strip(db, "parent_maa_01", ocr_text="Metformin 500 mg EXP Jan 2023", blur_score=180, glare_fraction=0.02)
        self.assertEqual(expired["status"], "expired_warning")
        self.assertRegex(expired["spokenMessage"], r"(?i)expiry")

        db.execute(
            "INSERT INTO medicine_schedule (item_id, parent_id, drug_name, strength_value, strength_unit, time_of_day, active) VALUES ('med_look', 'parent_maa_01', 'Amlodipina', 5, 'mg', '09:00 PM (Fixed)', 1)"
        )
        ambig = verify_medicine_strip(db, "parent_maa_01", ocr_text="Amlodipin 5 mg EXP Mar 2027", blur_score=180, glare_fraction=0.02)
        self.assertEqual(ambig["status"], "ambiguous_ask_family")
        self.assertIn("G11", ambig["guardrailsTriggered"])

        parsed = parse_strip_text("Telma 40 mg EXP 11/2028")
        self.assertEqual(parsed["strengthValue"], 40.0)
        self.assertEqual(parsed["strengthUnit"], "mg")
        db.close()

    def test_u3_numpy_linucb_and_50_parent_replay(self):
        db = init_database(":memory:")
        block_slot(db, "parent_maa_01", "morning", "parent")
        set_family_slot_override(db, "parent_maa_01", "afternoon")
        plan = select_social_slot(db, "parent_maa_01")
        self.assertEqual(plan["chosenSlot"], "afternoon")
        self.assertEqual(plan["selectionReason"], "family_override")

        sim = run_bandit_replay_simulation(num_parents=50, days=30)
        self.assertEqual(sim["numParents"], 50)
        self.assertGreater(sim["linucbMeanReward"], sim["fixedEveningMeanReward"])
        db.close()

    def test_u4_event_only_digest_and_g6_holdback(self):
        db = init_database(":memory:")
        cfg = get_config()
        handle_parent_utterance(db, "parent_maa_01", utterance="secret bank password mat batana", config=cfg)

        digest = build_evening_digest(db, "parent_maa_01", cfg)
        self.assertFalse(digest["stopped"])
        self.assertNotRegex(digest["text"], r"(?i)bank password")
        self.assertGreaterEqual(len(digest["privacyFilterLog"]), 1)

        stop = handle_family_reply(db, "parent_maa_01", "stop", cfg)
        self.assertEqual(stop["intent"], "stop_digest")
        paused = build_evening_digest(db, "parent_maa_01", cfg)
        self.assertTrue(paused["stopped"])
        db.close()

    def test_u5_pytorch_kws_and_escalation_ladder(self):
        summary = get_kws_model_summary()
        self.assertEqual(summary["architecture"], "PyTorch DSCNNKeywordSpotter")
        self.assertGreater(summary["parameters"], 1000)

        db = init_database(":memory:")
        cfg = get_config()
        spot = spot_distress_keyword("haan gir gaya hoon")
        self.assertTrue(spot["hit"])

        conf = trigger_distress_confirmation(db, "parent_maa_01", str(spot["keyword"]), float(spot["score"]))
        self.assertEqual(conf["state"], "CONFIRM_ASKED")

        esc1 = advance_escalation(db, str(conf["escId"]), "timeout", cfg)
        self.assertEqual(esc1["state"], "ESCALATE_L1")
        self.assertTrue(esc1["dial112InstructionIncluded"])
        self.assertIn("112", esc1["spokenPrompt"])

        esc2 = advance_escalation(db, str(conf["escId"]), "child_unanswered", cfg)
        self.assertEqual(esc2["state"], "ESCALATE_L2")
        db.close()

    def test_http_router_serves_frontend_and_api(self):
        db = init_database(":memory:")
        cfg = get_config()

        s1, _, b1 = dispatch_request(db, cfg, "GET", "/")
        self.assertEqual(s1, 200)
        self.assertIn("AkelaSaathi", b1.decode("utf-8"))

        s2, _, b2 = dispatch_request(db, cfg, "GET", "/api/health")
        self.assertEqual(s2, 200)
        health = json.loads(b2.decode("utf-8"))
        self.assertTrue(health["ok"])
        self.assertFalse(health["keysRequired"])

        s3, _, b3 = dispatch_request(db, cfg, "GET", "/api/state")
        self.assertEqual(s3, 200)
        state = json.loads(b3.decode("utf-8"))
        self.assertEqual(state["parent"]["parent_id"], "parent_maa_01")
        self.assertIn("mlRuntime", state)
        db.close()

    def test_multi_topic_non_repetitive_hinglish_and_wav_acoustics(self):
        db = init_database(":memory:")
        cfg = get_config()

        r1 = handle_parent_utterance(db, "parent_maa_01", utterance="Raat ko neend nahi aayi", config=cfg)
        r2 = handle_parent_utterance(db, "parent_maa_01", utterance="Raat ko neend nahi aayi", config=cfg)
        self.assertNotEqual(r1["reply"], r2["reply"])

        r3 = handle_parent_utterance(db, "parent_maa_01", utterance="Aaj baarish aur thand badh gayi hai", config=cfg)
        self.assertIn("mausam", r3["reply"].lower())

        r4 = handle_parent_utterance(db, "parent_maa_01", utterance="Aaj maine chhat par tulsi lagayi", config=cfg)
        self.assertEqual(r4["matchedTopic"], "dynamic_reflection")

        # Synthesize 2 seconds of 16 kHz voiced sine wave WAV -> verify wav_numpy_scipy extraction
        buf = io.BytesIO()
        sr = 16000
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            frames = bytearray()
            for i in range(sr * 2):
                val = int(12000 * math.sin(2 * math.pi * 190 * i / sr))
                frames.extend(struct.pack("<h", val))
            wf.writeframes(bytes(frames))
        wav_b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        r5 = handle_parent_utterance(db, "parent_maa_01", utterance="Aaj chai acchi bani", audio_base64=wav_b64, config=cfg)
        self.assertEqual(r5["acousticSource"], "wav_numpy_scipy")
        db.close()

    def test_webauthn_biometric_and_camera_face_auth(self):
        db = init_database(":memory:")
        cfg = get_config()

        # 1. WebAuthn platform passkey registration + login
        reg_opts = begin_webauthn_register(db, user_id="rohan_caregiver", display_name="Rohan (Caregiver)")
        reg_client = base64.urlsafe_b64encode(
            json.dumps({"type": "webauthn.create", "challenge": reg_opts["challenge"]}).encode("utf-8")
        ).rstrip(b"=").decode("ascii")
        reg_res = finish_webauthn_register(
            db,
            credential_id="cred_winhello_01",
            client_data_b64=reg_client,
            attestation_obj_b64="att_dummy",
            display_name="Rohan (Caregiver)",
        )
        self.assertTrue(reg_res["enrolled"])

        login_opts = begin_webauthn_login(db)
        login_client = base64.urlsafe_b64encode(
            json.dumps({"type": "webauthn.get", "challenge": login_opts["challenge"]}).encode("utf-8")
        ).rstrip(b"=").decode("ascii")
        login_res = finish_webauthn_login(db, credential_id="cred_winhello_01", client_data_b64=login_client)
        self.assertTrue(login_res["verified"])
        self.assertEqual(login_res["session"]["method"], "webauthn_device_biometric")

        # 2. Camera Face enrollment + matching verification + mismatch rejection
        face_a = Image.new("L", (160, 120), color=180)
        da = ImageDraw.Draw(face_a)
        da.ellipse((45, 20, 115, 100), fill=130, outline=40, width=3)
        da.ellipse((62, 45, 72, 55), fill=30)
        da.ellipse((88, 45, 98, 55), fill=30)
        da.arc((64, 65, 96, 85), 0, 180, fill=30, width=2)
        buf_a = io.BytesIO()
        face_a.save(buf_a, format="PNG")
        b64_a = base64.b64encode(buf_a.getvalue()).decode("ascii")

        enr = enroll_face_profile(db, image_b64=b64_a, user_id="rohan_caregiver", display_name="Rohan (Caregiver)")
        self.assertTrue(enr["enrolled"])

        match_res = verify_face_login(db, image_b64=b64_a)
        self.assertTrue(match_res["verified"])
        self.assertGreater(match_res["similarity"], 0.95)

        # Very different pattern -> rejected
        face_b = Image.new("L", (160, 120), color=40)
        db_draw = ImageDraw.Draw(face_b)
        db_draw.rectangle((30, 15, 130, 105), fill=210, outline=10, width=4)
        buf_b = io.BytesIO()
        face_b.save(buf_b, format="PNG")
        b64_b = base64.b64encode(buf_b.getvalue()).decode("ascii")
        mismatch_res = verify_face_login(db, image_b64=b64_b)
        self.assertFalse(mismatch_res["verified"])

        # HTTP auth status endpoint
        st_code, _, st_body = dispatch_request(db, cfg, "GET", f"/api/auth/status?token={match_res['session']['token']}")
        self.assertEqual(st_code, 200)
        self.assertTrue(json.loads(st_body.decode("utf-8"))["authenticated"])
        db.close()

    def test_api_pydantic_validation_openapi_and_multi_parent(self):
        db = init_database(":memory:")
        cfg = get_config()

        # OpenAPI 3.1 & self-hosted docs
        s_doc, ct_doc, b_doc = dispatch_request(db, cfg, "GET", "/api/docs")
        self.assertEqual(s_doc, 200)
        self.assertIn("text/html", ct_doc)
        self.assertIn("AkelaSaathi REST API", b_doc.decode("utf-8"))

        s_oas, _, b_oas = dispatch_request(db, cfg, "GET", "/api/openapi.json")
        self.assertEqual(s_oas, 200)
        oas = json.loads(b_oas.decode("utf-8"))
        self.assertEqual(oas["openapi"], "3.1.0")
        self.assertIn("/api/strip/verify", oas["paths"])
        self.assertIn("/voice/incoming", oas["paths"])

        # Pydantic 422 validation error on invalid payload
        s_bad, _, b_bad = dispatch_request(
            db,
            cfg,
            "POST",
            "/api/voice/utterance",
            json.dumps({"utterance": "", "slot": "invalid_slot"}).encode("utf-8"),
        )
        self.assertEqual(s_bad, 422)
        err_json = json.loads(b_bad.decode("utf-8"))
        self.assertEqual(err_json["code"], "validation_error")

        # Multi-parent creation + isolated trend check
        s_cp, _, b_cp = dispatch_request(
            db,
            cfg,
            "POST",
            "/api/parents",
            json.dumps({"name": "Shanti Devi", "city": "Pune", "phone": "+919800009999"}).encode("utf-8"),
        )
        self.assertEqual(s_cp, 201)
        new_pid = json.loads(b_cp.decode("utf-8"))["parent"]["parent_id"]

        s_tr, _, b_tr = dispatch_request(db, cfg, "GET", f"/api/family/{new_pid}/trend")
        self.assertEqual(s_tr, 200)
        self.assertEqual(json.loads(b_tr.decode("utf-8"))["status"], "collecting")

        # Pipeline Section 8.3 canonical aliases
        s_tw, ct_tw, b_tw = dispatch_request(db, cfg, "POST", "/voice/incoming")
        self.assertEqual(s_tw, 200)
        self.assertIn("application/xml", ct_tw)
        self.assertIn("<Stream", b_tw.decode("utf-8"))

        s_wa, _, b_wa = dispatch_request(
            db,
            cfg,
            "POST",
            "/webhooks/whatsapp",
            json.dumps({"reply": "call now"}).encode("utf-8"),
        )
        self.assertEqual(s_wa, 200)
        self.assertEqual(json.loads(b_wa.decode("utf-8"))["intent"], "call_now")
        db.close()

    def test_strict_bearer_auth_scheduled_jobs_and_docs_try_runner(self):
        db = init_database(":memory:")
        strict_cfg = replace(get_config(), require_auth=True)

        # Unauthenticated /api/state is blocked with 401 when REQUIRE_AUTH=true
        s_unauth, _, b_unauth = dispatch_request(db, strict_cfg, "GET", "/api/state")
        self.assertEqual(s_unauth, 401)
        self.assertEqual(json.loads(b_unauth.decode("utf-8"))["code"], "unauthorized")

        # /api/health and /api/docs remain accessible
        s_h, _, _ = dispatch_request(db, strict_cfg, "GET", "/api/health")
        self.assertEqual(s_h, 200)
        s_docs, _, b_docs = dispatch_request(db, strict_cfg, "GET", "/api/docs")
        self.assertEqual(s_docs, 200)
        self.assertIn("Execute Request", b_docs.decode("utf-8"))

        # Demo login issues token -> Bearer header unlocks /api/state and /api/jobs/run
        s_login, _, b_login = dispatch_request(
            db,
            strict_cfg,
            "POST",
            "/api/auth/demo-login",
            json.dumps({"userId": "rohan_caregiver"}).encode("utf-8"),
        )
        self.assertEqual(s_login, 200)
        token = json.loads(b_login.decode("utf-8"))["session"]["token"]
        auth_headers = {"Authorization": f"Bearer {token}"}

        s_auth, _, _ = dispatch_request(db, strict_cfg, "GET", "/api/state", headers=auth_headers)
        self.assertEqual(s_auth, 200)

        s_job, _, b_job = dispatch_request(db, strict_cfg, "POST", "/api/jobs/run", b"{}", headers=auth_headers)
        self.assertEqual(s_job, 200)
        job_res = json.loads(b_job.decode("utf-8"))
        self.assertEqual(job_res["parentsProcessed"], 1)
        self.assertIn("nightly_drift", job_res["jobs"])
        db.close()

    def test_runtime_service_keys_and_platform_x_api_key(self):
        db = init_database(":memory:")
        strict_cfg = replace(get_config(), require_auth=True)

        # Login to create & manage keys
        _, _, b_login = dispatch_request(db, strict_cfg, "POST", "/api/auth/demo-login", b"{}")
        token = json.loads(b_login.decode("utf-8"))["session"]["token"]
        bearer_headers = {"Authorization": f"Bearer {token}"}

        # 1. Save external integration key -> flips Sarvam status live without restart
        s_put, _, b_put = dispatch_request(
            db,
            strict_cfg,
            "PUT",
            "/api/settings/keys",
            json.dumps({"SARVAM_API_KEY": "sk_sarvam_test_987654"}).encode("utf-8"),
            headers=bearer_headers,
        )
        self.assertEqual(s_put, 200)
        put_json = json.loads(b_put.decode("utf-8"))
        self.assertTrue(put_json["integrations"]["sarvam"]["configured"])
        self.assertEqual(put_json["keys"]["SARVAM_API_KEY"]["masked"], "sk_s...7654")

        # 2. Generate AkelaSaathi platform X-API-Key and authenticate /api/state with it
        s_pk, _, b_pk = dispatch_request(
            db,
            strict_cfg,
            "POST",
            "/api/keys",
            json.dumps({"name": "External Client"}).encode("utf-8"),
            headers=bearer_headers,
        )
        self.assertEqual(s_pk, 201)
        created = json.loads(b_pk.decode("utf-8"))
        raw_api_key = created["apiKey"]
        self.assertTrue(raw_api_key.startswith("ak_live_"))

        s_api, _, _ = dispatch_request(db, strict_cfg, "GET", "/api/state", headers={"X-API-Key": raw_api_key})
        self.assertEqual(s_api, 200)

        # Revoke -> 401
        s_rev, _, _ = dispatch_request(db, strict_cfg, "DELETE", f"/api/keys/{created['keyId']}", headers=bearer_headers)
        self.assertEqual(s_rev, 200)
        s_after, _, _ = dispatch_request(db, strict_cfg, "GET", "/api/state", headers={"X-API-Key": raw_api_key})
        self.assertEqual(s_after, 401)
        db.close()

    def test_hindi_tts_devanagari_script_and_bulbul_fallback(self):
        db = init_database(":memory:")
        cfg = get_config()

        # Utterance returns proper Devanagari speechText for natural hi-IN pronunciation
        s_u, _, b_u = dispatch_request(
            db,
            cfg,
            "POST",
            "/api/voice/utterance",
            json.dumps({"utterance": "Namaste Maa", "slot": "evening"}).encode("utf-8"),
        )
        self.assertEqual(s_u, 200)
        u_json = json.loads(b_u.decode("utf-8"))
        self.assertIn("speechText", u_json)
        self.assertRegex(u_json["speechText"], r"[\u0900-\u097F]")

        # TTS endpoint cleanly maps Female & Male Hindi voices with Devanagari speechText (bounded timeout offline)
        import os

        prev_offline_tts = os.environ.get("AKELASAATHI_OFFLINE_TTS")
        os.environ["AKELASAATHI_OFFLINE_TTS"] = "1"
        try:
            s_t, _, b_t = dispatch_request(
                db,
                cfg,
                "POST",
                "/api/voice/tts",
                json.dumps({"text": "Namaste Maa, aaj chai piya aapne?", "gender": "male"}).encode("utf-8"),
            )
            self.assertEqual(s_t, 200)
            t_json = json.loads(b_t.decode("utf-8"))
            self.assertEqual(t_json["mode"], "key_not_set_browser_hindi_fallback")
            self.assertEqual(t_json["gender"], "male")
            self.assertIn("नमस्ते", t_json["speechText"])
            self.assertIn("चाय", t_json["speechText"])

            s_f, _, b_f = dispatch_request(
                db,
                cfg,
                "POST",
                "/api/voice/tts",
                json.dumps({"text": "Namaste Maa, aaj chai piya aapne?", "gender": "female"}).encode("utf-8"),
            )
            self.assertEqual(s_f, 200)
            f_json = json.loads(b_f.decode("utf-8"))
            self.assertEqual(f_json["mode"], "key_not_set_browser_hindi_fallback")
            self.assertEqual(f_json["gender"], "female")
            self.assertIn("नमस्ते", f_json["speechText"])
        finally:
            if prev_offline_tts is None:
                os.environ.pop("AKELASAATHI_OFFLINE_TTS", None)
            else:
                os.environ["AKELASAATHI_OFFLINE_TTS"] = prev_offline_tts
        db.close()

    def test_male_elder_parent_salutation_and_grammar(self) -> None:
        db = init_database(":memory:")
        cfg = get_config()

        # Create male elder profile (Papa)
        status, _, body = dispatch_request(
            db,
            cfg,
            "POST",
            "/api/parents",
            json.dumps({
                "name": "Rameshwar Prasad",
                "city": "Varanasi",
                "phone": "+919877776655",
                "gender": "male",
                "salutation": "Papa",
            }).encode("utf-8"),
        )
        self.assertEqual(status, 201)
        papa_id = json.loads(body.decode("utf-8"))["parent"]["parent_id"]

        # Greeting addresses him as Papa
        s1, _, b1 = dispatch_request(
            db,
            cfg,
            "POST",
            "/api/voice/utterance",
            json.dumps({"parentId": papa_id, "utterance": "Namaste", "slot": "morning"}).encode("utf-8"),
        )
        self.assertEqual(s1, 200)
        self.assertIn("Papa", json.loads(b1.decode("utf-8"))["reply"])

        # Emotional / thank-you turns use masculine respectful Hindi grammar
        for msg in ("Aaj thoda akela lag raha hai", "Aaj thoda akela lag raha hai", "Shukriya"):
            _, _, bx = dispatch_request(
                db,
                cfg,
                "POST",
                "/api/voice/utterance",
                json.dumps({"parentId": papa_id, "utterance": msg, "slot": "evening"}).encode("utf-8"),
            )
            rep = json.loads(bx.decode("utf-8"))["reply"]
            self.assertNotIn("sakti", rep)
            self.assertNotIn("akeli", rep)
            self.assertNotIn("chahengi", rep)

        # Evening digest addresses Papa cleanly
        s_d, _, b_d = dispatch_request(
            db,
            cfg,
            "POST",
            "/api/digest/generate",
            json.dumps({"parentId": papa_id}).encode("utf-8"),
        )
        self.assertEqual(s_d, 200)
        self.assertIn("Papa", json.loads(b_d.decode("utf-8"))["text"])

        # PATCH /api/parents/{id} updates salutation live (e.g. Babaji)
        s_p, _, b_p = dispatch_request(
            db,
            cfg,
            "PATCH",
            f"/api/parents/{papa_id}",
            json.dumps({"gender": "male", "salutation": "Babaji"}).encode("utf-8"),
        )
        self.assertEqual(s_p, 200)
        self.assertEqual(json.loads(b_p.decode("utf-8"))["parent"]["salutation"], "Babaji")

        s2, _, b2 = dispatch_request(
            db,
            cfg,
            "POST",
            "/api/voice/utterance",
            json.dumps({"parentId": papa_id, "utterance": "Pranam", "slot": "evening"}).encode("utf-8"),
        )
        self.assertEqual(s2, 200)
        self.assertIn("Babaji", json.loads(b2.decode("utf-8"))["reply"])
        db.close()

    def test_multi_turn_stateful_chat_and_llm_keys(self) -> None:
        db = init_database(":memory:")
        cfg = get_config()

        # Turn 1: Greeting on a clean parent profile
        s_cp, _, b_cp = dispatch_request(
            db,
            cfg,
            "POST",
            "/api/parents",
            json.dumps({"name": "Sita Devi", "city": "Indore", "phone": "+919800003344", "gender": "female", "salutation": "Maa"}).encode("utf-8"),
        )
        self.assertEqual(s_cp, 201)
        chat_pid = json.loads(b_cp.decode("utf-8"))["parent"]["parent_id"]

        s1, _, b1 = dispatch_request(
            db,
            cfg,
            "POST",
            "/api/voice/utterance",
            json.dumps({"parentId": chat_pid, "utterance": "Namaste", "slot": "morning"}).encode("utf-8"),
        )
        self.assertEqual(s1, 200)
        r1 = json.loads(b1.decode("utf-8"))
        self.assertIn("chai", r1["reply"].lower())

        # Turn 2: Follow-up naming a specific dish ("poha") weaves exact entity cleanly
        s2, _, b2 = dispatch_request(
            db,
            cfg,
            "POST",
            "/api/voice/utterance",
            json.dumps({"parentId": chat_pid, "utterance": "Haan poha khaya", "slot": "morning"}).encode("utf-8"),
        )
        self.assertEqual(s2, 200)
        r2 = json.loads(b2.decode("utf-8"))
        self.assertIn("poha", r2["reply"].lower())

        # Turn 3: Direct conversational question about AkelaSaathi itself
        s3, _, b3 = dispatch_request(
            db,
            cfg,
            "POST",
            "/api/voice/utterance",
            json.dumps({"parentId": chat_pid, "utterance": "Tumhara naam kya hai, kaise ho?", "slot": "morning"}).encode("utf-8"),
        )
        self.assertEqual(s3, 200)
        self.assertIn("akelasaathi", json.loads(b3.decode("utf-8"))["reply"].lower())

        # Optional Groq / Gemini keys persist & clear cleanly in runtime settings
        s_put, _, b_put = dispatch_request(
            db,
            cfg,
            "PUT",
            "/api/settings/keys",
            json.dumps({"GROQ_API_KEY": "gsk_test_demo_key_123456", "GEMINI_API_KEY": "AIzaSy_test_demo_key_999"}).encode("utf-8"),
        )
        self.assertEqual(s_put, 200)
        k_json = json.loads(b_put.decode("utf-8"))
        self.assertTrue(k_json["integrations"]["groq"]["configured"])
        self.assertTrue(k_json["integrations"]["gemini"]["configured"])
        db.close()

    def test_automatic_image_ocr_extraction_without_manual_text(self) -> None:
        import base64
        import io
        from PIL import Image, ImageDraw, ImageFont

        db = init_database(":memory:")
        cfg = get_config()

        # Render a clear synthetic strip PNG with printed drug name, strength, and expiry
        img = Image.new("RGB", (640, 220), color=(248, 248, 245))
        draw = ImageDraw.Draw(img)
        font = ImageFont.load_default(size=28) if hasattr(ImageFont, "load_default") else None
        draw.rectangle([20, 20, 620, 200], outline=(30, 40, 60), width=3)
        draw.text((40, 48), "Amlodipine Tablets IP 5 mg", fill=(10, 15, 25), font=font)
        draw.text((40, 115), "EXP.03/2027", fill=(20, 20, 30), font=font)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        img_b64 = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

        # 1. Dedicated OCR extraction endpoint reads drug, strength, expiry directly from image
        s_ocr, _, b_ocr = dispatch_request(
            db,
            cfg,
            "POST",
            "/api/strip/ocr",
            json.dumps({"imageBase64": img_b64}).encode("utf-8"),
        )
        self.assertEqual(s_ocr, 200)
        ocr_json = json.loads(b_ocr.decode("utf-8"))
        self.assertIn("amlodipine", ocr_json["extractedText"].lower())
        self.assertEqual(ocr_json["parsed"]["strengthValue"], 5.0)

        # 2. Calling /api/strip/verify with imageBase64 and empty ocrText automatically OCRs and verifies
        s_ver, _, b_ver = dispatch_request(
            db,
            cfg,
            "POST",
            "/api/strip/verify",
            json.dumps({"parentId": "parent_maa_01", "ocrText": "", "imageBase64": img_b64}).encode("utf-8"),
        )
        self.assertEqual(s_ver, 200)
        ver_json = json.loads(b_ver.decode("utf-8"))
        self.assertEqual(ver_json["status"], "verified_match")
        self.assertIn("amlodipine", ver_json["extractedText"].lower())
        db.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
