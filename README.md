<div align="center">

<img src="assets/banner.svg" alt="AkelaSaathi - Hinglish-first voice companion for elderly parents" width="100%"/>

**A warm, non-clinical, safety-gated voice companion and medicine-strip verifier for elderly Indians whose children have moved away.**

<img src="assets/typing.svg" alt="Rotating tagline" width="100%"/>

<img src="assets/stats.svg" alt="Key numbers" width="100%"/>

![Python](https://img.shields.io/badge/Python-3.x-3776AB?logo=python&logoColor=white)
![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)
![Vite](https://img.shields.io/badge/Vite-frontend-646CFF?logo=vite&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-one--command%20run-2496ED?logo=docker&logoColor=white)
![CPU only](https://img.shields.io/badge/runs%20on-CPU%20only-0FA39A)
![Status](https://img.shields.io/badge/status-hackathon%20prototype-F29A1F)

[Features](#-features) · [How it works](#-how-it-works) · [Quick start](#-quick-start) · [Safety](#-safety-by-design) · [Project layout](#-project-layout) · [Team](#-team)

</div>

<img src="assets/divider.svg" alt="" width="100%"/>

## The problem

Over **140M Indians are aged 60+**, and many live apart from children who migrated for work. They face two daily risks: **isolation** and **medicine mix-ups**. Smart speakers fail them on cost, tone and privacy.

AkelaSaathi works over a **plain phone call plus the phone camera**. There is no new device and no app for the parent to learn.

| | Smart speakers | AkelaSaathi |
|---|---|---|
| Device | Costly new hardware | Any basic phone |
| Tone | Cold, scripted | Warm Hinglish, respectful “Aap” |
| Privacy | Always-on fear | Parent consents; family sees events, never raw audio |
| Errors | No safe fallback | Confirm, then escalate to family |

<img src="assets/divider.svg" alt="" width="100%"/>

## ✨ Features

Seven modules are implemented in this repo.

<img src="assets/modules.svg" alt="Seven modules" width="100%"/>

| # | Module | What it does | Why it matters |
|---|---|---|---|
| 1 | **🗣️ Dialog manager** | Runs the voice loop: detect end of speech, understand, reply in 1–2 short Hinglish sentences, one question per turn. | Feels like family, not a robot. Zero clinical advice. |
| 2 | **🌊 Voice drift detection** | Builds each parent’s **own** baseline from their first 10 calm calls, then watches acoustic and lexical changes with a nightly z-score and CUSUM. Fires only on **5 of 7 days** and passes a quality gate. | Gives family a soft nudge such as “Maa ki awaaz thodi shaant lagi”. **Never a diagnosis.** |
| 3 | **💊 Pill-strip OCR** | Say “Dawai check karo”, photograph the strip, check blur and glare, read the printed text, then match it against a medicine lexicon and the family schedule. | **Deterministic**: reads printed text only, with no AI guessing. Exact strength must match, expiry is always announced, similar names go to family. |
| 4 | **⏰ Circadian LinUCB scheduler** | A contextual bandit learns the best time of day to call. Reward is 1.0 for a call of 60 s or more, 0.3 for a brief call, 0 for a missed one. | More calls get answered. Medicine reminders stay **fixed**, and “Mat bulao” blocks a slot. |
| 5 | **💬 Event-only family digest** | An evening summary built from **structured events only**. | The language model never sees raw audio or transcripts. “Ye mat batana” holds items back. |
| 6 | **🚨 Distress escalation** | A keyword spotter is always on for phrases such as “bachao”, “gir gaya”, “seene mein dard” and “saans nahi aa rahi”. | Confirm first with “haan ya na”, then escalate. The parent is always told to dial **112**. |
| 7 | **🖥️ Web dashboard** | React 18 + Vite frontend for trends, schedule and family view. | Family sees what happened, in one place. |

### Escalation ladder

<img src="assets/ladder.svg" alt="Animated escalation ladder" width="100%"/>

```
Keyword heard
   │
   ▼
“Haan ya na?”  ──  na  ──►  carry on normally
   │ haan
   ▼
WhatsApp voice note + call to child
   │ no response
   ▼
Backup contact
   │
   ▼
Parent is told to dial 112   (we never claim services were called)
```

<img src="assets/divider.svg" alt="" width="100%"/>

## 🔄 How it works

<div align="center">
<img src="assets/pipeline.svg" alt="Animated voice pipeline" width="100%"/>
</div>

- **Event-sourced:** every call, score and alert is a logged, replayable event.
- **CPU-first:** heavy speech models are called through vendor APIs. Features, OCR and the bandit run on CPU.
- **Per-parent isolation:** baselines and bandit weights are never pooled across parents.
- **Parallel safety branch:** the keyword spotter runs beside speech recognition, so distress is caught even when the conversation is mid-flow.

See [`ARCHITECTURE.md`](ARCHITECTURE.md) for the full layer-by-layer design.

<img src="assets/divider.svg" alt="" width="100%"/>

## 🚀 Quick start

### Option A: Docker (one command)

```bash
docker-compose up --build
```

Then open **http://localhost:3000**.

No `.env` file or secret keys are needed to try it. External services (Sarvam AI, Twilio, Meta WhatsApp Cloud API) run in **local simulation mode** and show a “Key not set” message.

### Option B: Local virtual environment

```bash
# Windows (PowerShell)
.venv\Scripts\Activate.ps1
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
python -m unittest discover -s tests     # run the unit tests
python -m app.main                       # start the server
```

### Connect real services (optional)

Copy `.env.example` to `.env` and fill in your keys. **Never commit `.env`.**

| Service | Used for |
|---|---|
| Sarvam AI | Speech recognition, text-to-speech, replies |
| Twilio | Phone calls and the audio stream |
| Meta WhatsApp Cloud API | Family digest and voice notes |

<img src="assets/divider.svg" alt="" width="100%"/>

## 🛡️ Safety by design

Twelve guardrails are enforced in code, prompts and state machines.

| Medicine safety | Privacy | Emergency | Tone and care |
|---|---|---|---|
| **G2** No AI pill guessing | **G5** Digest sees events only | **G7** Always says dial 112 | **G1** Never a diagnosis |
| **G3** Bandit never moves medicine reminders | **G6** Parent controls sharing | **G8** Confirm before alarm | **G10** Short, warm Hinglish |
| **G4** Low confidence → offer family call | **G9** No pooled learning | | |
| **G11** Similar drug names → ask family | | | |
| **G12** Expired strip always announced | | | |

### Pass bars (design targets)

| Module | Target |
|---|---|
| Pill-strip OCR | **0** silent wrong-matches on 100+ real strips |
| Digest | **0** privacy leaks in digest tests |
| Keywords | Low false alarms per hour; confirm prompt in under 1 s |
| Voice drift | Detect simulated drift within 5–7 days |
| Scheduler | Higher answer rate than a fixed 6 PM call (simulated) |
| Speech | WER tracked per language, including 8 kHz phone audio, and reported honestly |

> These are targets and design checks, not real-world results. The scheduler curve uses synthetic parents.

---

## 🧰 Tech stack

| Layer | Tools |
|---|---|
| Backend | Python, NumPy, SciPy, scikit-learn, PyTorch (CPU), Pillow, SQLite |
| Frontend | React 18, Vite |
| Speech (vendor APIs) | Sarvam Saaras v4 (ASR), Bulbul v4 Flash (TTS), Sarvam-105B (replies) |
| Messaging and calls | Twilio, WhatsApp Cloud API |
| Packaging | Docker, docker-compose |

---

## 📁 Project layout

```
AkelaSaathi/
├── app/                 # backend: dialog, drift, OCR, scheduler, digest, distress
├── frontend/            # React 18 + Vite dashboard
├── data/                # datasets and lexicons
├── tests/               # unit tests
├── ARCHITECTURE.md      # layer-by-layer design
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── .env.example         # copy to .env, never commit .env
```

---

## 🗺️ Roadmap

- [x] Seven core modules with local simulation mode
- [ ] On-device PaddleOCR and TFLite deployment
- [ ] More Indic languages
- [ ] Pilot with consented families

---

## 👥 Team

**Team BroCode** · VIT Bhopal University · *Scaler × Wispr Flow: India Runs on Voice*

| Member | Focus |
|---|---|
| **Aklesh Swain** | Voice UX, Hinglish prompts, web UI |
| **Aryana Sharma** | Consent scripts, strip photos, Hindi keyword clips, QA |
| **Saurjyesh Mekap** | Backend, ML, bandit, OCR, FastAPI |

---

<div align="center">

*Built so that a parent’s phone rings with a familiar voice, and family never has to wonder.*

</div>
