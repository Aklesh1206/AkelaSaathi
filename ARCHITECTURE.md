# AkelaSaathi — System Architecture

## 1. Layered System Diagram

```mermaid
flowchart TB
  subgraph CLIENT["L0 · Client Layer (React 18 + Vite)"]
    UI1["BiometricLoginGate (WebAuthn Passkey + Camera Face)"]
    UI2["Care Overview & Human Timeline"]
    UI3["Voice Companion (Web Speech + 16kHz PCM WAV)"]
    UI4["Medicine Strip Check (Photo Dropzone + Lexicon)"]
    UI5["Family & Schedule (Charts, Digest, LinUCB)"]
    APIClient["frontend/src/api/client.js"]
  end

  subgraph API["L1 · API Gateway & Validation Layer (app/api/)"]
    HTTP["ThreadingHTTPServer + Thread Lock (0.0.0.0:3000)"]
    Router["ApiRouter (Route matching, X-Request-ID, Timing, CORS)"]
    Schemas["Pydantic v2 Schemas (Request validation -> 422 JSON)"]
    OpenAPI["OpenAPI 3.1 JSON (/api/openapi.json) + Local Docs (/api/docs)"]
  end

  subgraph SERVICES["L2 · Domain Services (app/services/)"]
    Auth["auth_service.py (WebAuthn + Face Cosine Similarity + Sessions)"]
    Dialog["dialog_manager.py (Hinglish Intent Router + Anti-Repetition)"]
    Drift["drift_service.py (10-Call Baseline + Z-Score + CUSUM)"]
    Bandit["linucb_scheduler.py (4-Arm Disjoint LinUCB + 50-Parent Replay)"]
    Digest["digest_service.py (Events-Only Builder + Privacy Filter)"]
    Esc["escalation_machine.py (Confirm-Then-Escalate + 112 Guidance)"]
  end

  subgraph ML["L3 · CPU ML & Vision Pipeline (app/ml/)"]
    AudioML["audio_features.py (NumPy/SciPy WAV + sklearn.Ridge + IsolationForest)"]
    KWS["keyword_spotter.py (PyTorch DSCNNKeywordSpotter + Phonetic)"]
    OCR["strip_ocr.py (Pillow+NumPy 2D Laplacian + Regex + Levenshtein)"]
  end

  subgraph GUARD["Cross-Cutting · Safety & Privacy Guardrails (app/utils/guardrails.py)"]
    G["G1 Non-Clinical · G2 Deterministic OCR · G3 Fixed Meds · G5 Events-Only · G6 Hold-Back · G7 112 Rule"]
  end

  subgraph DATA["L4 · Persistence & External Integrations"]
    SQLite[("SQLite WAL (19 Tables)")]
    Ext["Optional Keys: Sarvam-105B · Twilio · Meta WhatsApp Cloud API"]
  end

  CLIENT --> APIClient --> HTTP --> Router --> Schemas --> SERVICES
  Router --> OpenAPI
  SERVICES --> ML
  SERVICES --> GUARD
  SERVICES --> SQLite
  Dialog -. "when SARVAM_API_KEY set" .-> Ext
  Digest -. "when WHATSAPP_TOKEN set" .-> Ext
```

## 2. Directory & Responsibility Map

| Layer | Path | Responsibility |
|---|---|---|
| **Frontend** | `frontend/src/api/client.js` | Centralized HTTP client, Bearer token injection, typed endpoint wrappers |
| **Frontend** | `frontend/src/components/` | `AmbientBackdrop`, `BiometricLoginGate`, `Charts` (`DriftChart`, `ReplayChart`) |
| **Frontend** | `frontend/src/App.jsx` | App shell, theme state (`light`/`dark`), reactive aura state, 5 workspace views |
| **API Layer** | `app/api/router.py` | Path-parameter router, `X-Request-ID`, latency headers, CORS, JSON error envelope |
| **API Layer** | `app/api/schemas.py` | Pydantic v2 request validation models with structured `422` field errors |
| **API Layer** | `app/api/openapi.py` | OpenAPI 3.1 schema generator + self-hosted `/api/docs` HTML explorer |
| **API Layer** | `app/api/routes.py` | Route registrations cleanly mapped to domain services |
| **Services** | `app/services/` | Stateless domain logic (Auth, Dialog, Drift, LinUCB, Digest, Escalation) |
| **ML Pipeline** | `app/ml/` | PyTorch DS-CNN (`keyword_spotter.py`), scikit-learn Ridge/IsolationForest (`audio_features.py`), Pillow+NumPy Laplacian OCR gate (`strip_ocr.py`) |
| **Database** | `app/db/database.py` | SQLite WAL schema, auto-migration, demo seed data |
| **Runtime** | `Dockerfile`, `docker-compose.yml`, `.venv` | Isolated Python 3.13 virtual environment + multi-stage Node 24 React build on port `3000` |
