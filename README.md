# AkelaSaathi — Working Prototype (Python Virtual Environment + ML Pipeline + Frontend + Docker)

**AkelaSaathi** ("alone companion") is a Hinglish-first voice companion prototype for elderly Indians living apart from their migrated children, built from the specification in `pipeline.md` (Team BroCode).

## Quick Start (One Command with Docker)

```bash
docker-compose up --build
```
(Or `docker compose up --build` on Docker Compose v2.)

Inside the container, the Dockerfile creates an isolated Python virtual environment (`/app/.venv`), installs `requirements.txt`, and serves the frontend + Python backend + ML pipeline on **`http://localhost:3000`**.

- **No `.env` file required.**
- **No secret keys required.** External services (Sarvam AI, Twilio Voice/SMS, Meta WhatsApp Cloud API) automatically run in local simulation mode and display a clear `Key not set` message when keys are omitted.

## Local Virtual Environment (`.venv`)

```powershell
# Activate virtual environment on Windows:
.\.venv\Scripts\Activate.ps1

# Run unit tests:
python -m unittest discover -s tests -v

# Start server on http://0.0.0.0:3000:
python -m app.main
```

## Implemented Modules & ML Pipeline

1. **Core Hinglish Voice Loop (`app/services/dialog_manager.py`)** — Warm respectful (*"aap"*) Hinglish conversation, privacy hold-back (*"ye mat batana"*), slot blocking (*"mat bulao"*), strip verification trigger (*"dawai check karo"*), consent revocation, and optional `Sarvam-105B` live integration.
2. **U1: Acoustic & Lexical Drift Pipeline (`app/ml/audio_features.py`, `app/services/drift_service.py`)** — NumPy/SciPy WAV feature extractor, `scikit-learn` `Ridge` arousal/valence side-channel (M8), `scikit-learn` `IsolationForest` call-pattern anomaly detector (M10), quality gate (`voiced_s >= 30s`), 10-calm-call baseline (`"collecting"` until complete), and per-speaker z-score + CUSUM (`k=0.5, h=4.0`) with a 5-of-7-day persistence rule (**G1**).
3. **U2: Deterministic Pill-Strip OCR-to-Voice (`app/ml/strip_ocr.py`)** — Server-side `Pillow + NumPy` 2D Laplacian blur/glare image quality gate (**G4**), regex parser, Levenshtein drug-lexicon matching, exact strength validation, ambiguity guard (**G11**), and always-announced expiry (**G12**). Zero LLMs in the loop (**G2**).
4. **U3: Circadian LinUCB Scheduler (`app/services/linucb_scheduler.py`)** — Per-parent 4-arm NumPy Disjoint LinUCB (`np.linalg.inv`, `A_a`/`b_a` persisted in SQLite), fixed medicine schedules (**G3**), blocked slots, family overrides, 1 trial/week exploration cap, and a 50-parent × 30-day offline replay simulator.
5. **U4: Event-Only Family Digest (`app/services/digest_service.py`)** — Reads structured SQLite `events` only (**G5**), strips withheld (`hold_back`) and non-clinical items (**G6**), previews WhatsApp templates + SMS fallback, and classifies family replies (`call now`, `stop`, `acknowledge`).
6. **U5: Zero-Touch Distress Escalation (`app/ml/keyword_spotter.py`, `app/services/escalation_machine.py`)** — CPU PyTorch `DSCNNKeywordSpotter` (`torch.nn.Module`) + Hinglish phonetic spotter, `CONFIRM_ASKED` ("Haan/Na") state machine (**G8**) → `ESCALATE_L1` (child) → `ESCALATE_L2` (backup contact) with explicit **112** instruction (**G7**).
7. **Interactive React 18 + Vite Frontend (`frontend/src/App.jsx`, `frontend/src/styles.css`)** — 4-tab interactive GUI with **Light & Dark Mode**, hoverable SVG CUSUM & LinUCB replay charts, live countdown escalation panel, PCM WAV + Web Speech mic capture, and Pillow+NumPy strip image preview, served directly at `http://localhost:3000`.
