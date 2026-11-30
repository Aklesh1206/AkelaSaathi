# AkelaSaathi — Market Sizing, Business Model, GTM & Measured Validation

> Built for **Scaler × Wispr Flow: India Runs on Voice** (**Team BroCode**, VIT Bhopal University).  
> Every figure below separates **published demographic baselines**, **transparent bottom-up business assumptions**, and **real measured CPU benchmarks** from [`scripts/run_benchmarks.py`](scripts/run_benchmarks.py).

---

## 1. Market Sizing (TAM → SAM → SOM)

### Demographic Anchors (Published National Data)
- **149 million** Indians aged **60+** (~10.5% of population, projected to reach 347M by 2050 — *UNFPA India Ageing Report 2023*).
- **5.7%** live **completely alone** (~8.49M single-elder households) and **20.3%** live **with spouse only** (~30.25M elders ≈ 15.12M couple households) — *Longitudinal Ageing Study in India (LASI Wave-1)*.
- **Combined Empty-Nester Base:** `8.5M + 15.1M` = **~23.6 million Indian households** living without adult children in the home.

### Bottom-Up Valuation (at `₹299/month` = `₹3,588/year` Care Tier Anchor)

| Tier | Scope & Exact Formula | Households | Annual Value (`INR`) | Annual Value (`USD` @ ₹83) |
|---|---|---:|---:|---:|
| **TAM** *(Total Addressable Market)* | All empty-nester Indian households (`8.5M` alone + `15.1M` spouse-only) × `₹3,588/yr` | **23.6M** | **₹8,468 Cr** | **~$1.02B** |
| **SAM** *(Serviceable Available Market)* | Hindi/Hinglish belt (`45%` = `10.62M`) × adult child in Tier-1 metro/NRI diaspora paying digitally (`35%`) × `₹3,588/yr` | **3.7M** | **₹1,328 Cr** | **~$160M** |
| **SOM — Year 1** *(Pilot → Early Paid)* | `0.135%` of SAM via campus/alumni pilots, RWA clubs & diagnostic partnerships × `₹3,588/yr` | **5,000** | **₹1.79 Cr** | **~$216K** |
| **SOM — Year 3** *(Scale B2C + B2B2C)* | `0.81%` of SAM (`65%` B2C Care/NRI + `35%` RWA/clinic/insurer cohorts) × `₹3,588/yr` | **30,000** | **₹10.76 Cr** | **~$1.30M** |

---

## 2. Pricing & Revenue Model

Children or employers/RWAs pay; **the elderly parent never touches a paywall or app**.

| Plan | Price | Target Buyer | Included Features |
|---|---:|---|---|
| **Saathi Lite** | **₹99 / mo** *(₹0 web trial)* | Cost-sensitive domestic families | WhatsApp medicine schedule + camera strip OCR check + simulated/missed-call digest |
| **Saathi Care** *(Core)* | **₹299 / mo** *(₹2,999/yr)* | Domestic migrant children in metros | Daily 3-min AI Hinglish voice call (Male/Female neural voice) + evening WhatsApp digest + distress 112 escalation + U1 voice drift alert |
| **Saathi NRI / Plus** | **₹599 / mo** *($7.99/mo)* | NRI children abroad (US/UK/UAE/SG) | Extended daily calls + timezone-aware WhatsApp voice notes + backup neighbour/relative call tree + bilingual English/Hinglish dashboard |
| **B2B2C Institutional** | **₹199 / parent / mo** *(min 100 seats)* | RWAs, senior living communities, chronic-care clinics, insurers | Branded resident check-in cohort, adherence reporting, white-label API access (`X-API-Key`) |

---

## 3. Per-Family Unit Economics & Telephony Cost Engineering

**Critical unit-economics insight from live API pricing:**  
Using global Twilio India PSTN (`~$0.0496/min ≈ ₹4.12/min`) plus bundled voice-agent streams (`₹3.25/min`) would cost **~₹663/month** for 90 call minutes — making a `₹299` consumer plan **margin-negative**.

**AkelaSaathi's CPU + Domestic SIP Architecture solves this:**
- Route PSTN calls over domestic Indian SIP trunks (**Exotel / Vobiz ~₹0.45/min**) instead of international PSTN.
- Run **U1 Drift (Ridge/CUSUM/IsolationForest), U2 Strip OCR (Pillow 2D Laplacian + Levenshtein), U3 LinUCB, and U5 KWS (11,642-param PyTorch DS-CNN)** entirely on **CPU** (`₹0` GPU inference cost).
- Keep the voice loop concise (Guardrail **G10**: 1–2 short Hinglish sentences → **~3 min/day = 90 min/month**).

### Monthly Unit Economics Breakdown (`Saathi Care ₹299/mo` @ 90 min/mo)

| Cost Component | Unit Rate | Monthly Cost (`INR`) |
|---|---|---:|
| Domestic SIP PSTN Calling (Exotel / Vobiz) | `₹0.45 / min × 90 min` | `₹40.50` |
| Speech Recognition (Sarvam Saaras ASR) | `₹0.50 / min × 90 min` | `₹45.00` |
| Hinglish LLM + Neural TTS (Sarvam-105B / Edge Neural) | `~₹0.35 / min × 90 min` | `₹31.50` |
| WhatsApp Cloud Utility Digest | `~₹0.25 × 30 days` | `₹7.50` |
| CPU Compute & SQLite/Storage Overhead | Fixed amortized | `₹4.00` |
| **Total Variable COGS / Family / Month** | — | **`₹128.50`** |

| Metric | **Saathi Care (`₹299/mo`)** | **Saathi NRI / Plus (`₹599/mo`, `₹155` COGS)** |
|---|---:|---:|
| **Monthly Gross Profit** | **`₹170.50`** | **`₹444.00`** |
| **Gross Margin %** | **`57.0%`** | **`74.1%`** |
| **Target Blended CAC** | `₹750` *(referral + metro clinic QR)* | `₹1,200` *(NRI diaspora Meta/LinkedIn)* |
| **CAC Payback Period** | **4.4 months** | **2.7 months** |
| **Expected Lifetime Gross Profit** *(14–16 mo tenure)* | `₹2,387` (**3.2× LTV:CAC**) | `₹7,104` (**5.9× LTV:CAC**) |

---

## 4. Go-To-Market (GTM) Plan

### Phase 1 · Zero-Burn Campus & Alumni Wedge (Days 1–45 · Target: 100 Trial → 40 Paid Families)
- **Channel:** Partner with student/faculty wellness cells and alumni groups starting at **VIT Bhopal** (students living in hostels whose parents live across MP, UP, Bihar, and Rajasthan).
- **Wedge Offer:** Free **14-day Phone Companion + Strip Check** setup during weekend home-visits; student sets medicine times once on their phone, parent only answers regular phone calls.
- **Zero-Hardware Adoption:** No smart speaker, no elder app install — phone number + 1 WhatsApp opt-in.

### Phase 2 · B2B2C Clinics, Diagnostics & NRI Referrals (Months 2–9 · Target: 5,000 Paying Families)
- **Chronic-Care Clinics & Pharmacies:** Place QR standees at hypertension/diabetes clinics (where Amlodipine & Metformin refills happen monthly). Clinic doctors earn goodwill from improved adherence without diagnostic liability (Guardrails **G1/G2**).
- **Urban RWA Senior Welfare Associations:** Pilot bulk society packs (`₹199/household`) in Lucknow, Jaipur, Indore, Pune, and NCR.
- **NRI Gifting Loop:** Market `Saathi Plus ($7.99/mo)` to Indian diaspora in US/UK/UAE — *"Daily Maa/Papa check-in + evening WhatsApp summary while you're in a different timezone."*

### Phase 3 · Insurance & Senior Living Partnerships (Months 10–36 · Target: 30,000 Families)
- **Senior Living Chains & Health Insurers:** Integrate via REST API (`X-API-Key` + OpenAPI 3.1) as an adherence & fall-check value-add for chronic-care riders.
- **Vernacular Expansion:** Roll out Marathi, Gujarati, Tamil, Bengali, and Telugu packs on the shared pipeline.

### Competitive Moat vs Alternatives

| Capability | Alexa / Google Home | Caregiver Portals / Apps | **AkelaSaathi** |
|---|---|---|---|
| Elder needs smartphone app or Wi-Fi speaker? | Yes (₹4,000+ hardware) | Yes (high drop-off) | **No — works on any basic phone call** |
| Safe medicine-strip check (no LLM guessing) | No | Manual entry only | **Yes — deterministic Blur + Regex + Schedule gate** |
| Non-clinical drift alert + privacy hold-back | No | Static logs | **Yes — 10-call CUSUM baseline + `"Ye mat batana"`** |
| Adapts call timing to elder's routine | Fixed alarms | Fixed notifications | **Yes — per-parent LinUCB bandit (G3 fixed meds)** |

---

## 5. Measured Prototype Validation (CPU Benchmarks + Pilot Gate)

All numbers below were **directly measured on the running Python + ML codebase** via [`scripts/run_benchmarks.py`](scripts/run_benchmarks.py) and `python -m unittest discover -s tests -v`:

| Module | Real Measured Result on Repo | Method & Scope |
|---|---|---|
| **Full Automated Test Suite** | **`15 / 15` tests passed (`2.78s`)** | End-to-end API, multi-parent G9 isolation, auth, TTS & ML integration (`tests/test_akelasaathi.py`) |
| **U3 Circadian LinUCB Scheduler** | **`0.669` vs `0.374` Fixed 6 PM (`+78.7%` mean reward uplift)**; random `0.398`; runtime `99.87 ms` | Reproducible 50-parent × 30-day (`1,500` call decisions) offline synthetic replay (`seed=4219`) |
| **U2 Deterministic Pill-Strip OCR Gate** | **`3 / 3` valid verified**, **`7 / 7` unsafe/ambiguous blocked**, **`0` silent wrong-matches**, avg **`3.23 ms`** CPU | 10 adversarial strips + real Pillow Gaussian-blur vs sharp PNG Laplacian gate checks |
| **U5 PyTorch DS-CNN Keyword Spotter** | **`8 / 8` distress recall**, **`0 / 8` benign false alarms**, avg **`3.59 ms`** CPU | 11,642-parameter `DSCNNKeywordSpotter` on Hindi distress vs everyday phrases |
| **U4 Digest Privacy Filter** | **`0` leaks** across `3 / 3` hold-back secrets (`"ye mat batana"`) | Live `build_evening_digest` + `apply_digest_privacy_filter` audit |
| **End-to-End Voice Turn + WAV Acoustics** | **`0.555 ms`** WAV extraction (`f0=188 Hz`), **`118.53 ms`** p50 / **`175.23 ms`** p95 full backend turn | 16 kHz PCM WAV processing + SQLite event logging + CUSUM update on CPU |

> **Transparency Note:** These are measured prototype and synthetic-population benchmarks; human effectiveness will be validated in our first **14-Day Consented Family Pilot**.

### Next Milestone: 14-Day Consented Family Pilot (10 Families — Pass/Fail Criteria)
1. **Call Answer Rate:** Achieve **≥ 75%** answered social check-ins by Day 14 (vs typical **~45–50%** fixed-time cold calls).
2. **Strip Safety:** Maintain **0** silent wrong-strength/expired confirmations across real kitchen lighting strip photos.
3. **Privacy Trust:** Maintain **0** leaked `"ye mat batana"` events in evening family digests.
4. **Retention & Willingness to Pay:** **≥ 70%** Day-14 active family continuation and **≥ 3 / 10** families opting into `₹299/mo` post-pilot.
