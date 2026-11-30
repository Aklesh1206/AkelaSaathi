"""OpenAPI 3.1 specification builder and interactive self-hosted API Explorer HTML."""

from __future__ import annotations

import html
import json

ENDPOINT_CATALOG = [
    ("GET", "/api/health", "System", "Runtime health, ML model summary, and integration key status", None),
    ("GET", "/api/state", "System", "Full dashboard snapshot for a parent", None),
    ("GET", "/api/openapi.json", "System", "OpenAPI 3.1 JSON specification", None),
    ("GET", "/api/docs", "System", "Interactive self-hosted API Explorer", None),
    ("POST", "/api/demo/reset", "System", "Reset and reseed demo SQLite database", {}),
    ("GET", "/api/jobs/status", "Jobs", "Check scheduled background worker status (nightly_drift, schedule_calls, evening_digest)", None),
    ("POST", "/api/jobs/run", "Jobs", "Manually trigger scheduled background jobs immediately", {}),
    ("GET", "/api/settings/keys", "API Keys", "Read masked integration key status (Sarvam, Twilio, WhatsApp)", None),
    ("PUT", "/api/settings/keys", "API Keys", "Save or clear external integration API keys at runtime", {"SARVAM_API_KEY": ""}),
    ("GET", "/api/keys", "API Keys", "List active AkelaSaathi platform API keys (X-API-Key)", None),
    ("POST", "/api/keys", "API Keys", "Generate a new AkelaSaathi X-API-Key (ak_live_...)", {"name": "Hackathon Test Client"}),
    ("DELETE", "/api/keys/{key_id}", "API Keys", "Revoke a platform API key", None),
    ("GET", "/api/parents", "Parents", "List all registered elderly parent profiles", None),
    ("POST", "/api/parents", "Parents", "Create a new isolated parent profile (G9) with gender & salutation", {"name": "Rameshwar Prasad", "city": "Jaipur", "phone": "+919800001111", "gender": "male", "salutation": "Papa"}),
    ("PATCH", "/api/parents/{parent_id}", "Parents", "Update parent profile gender, salutation, name, or city", {"gender": "male", "salutation": "Papa"}),
    ("GET", "/api/events", "Events", "Query structured event store (G5)", None),
    ("POST", "/api/consent", "Privacy", "Grant or withdraw parent consent per scope (G6)", {"parentId": "parent_maa_01", "scope": "digest", "granted": True}),
    ("GET", "/api/auth/status", "Auth", "Inspect active session and enrolled WebAuthn/Face credentials", None),
    ("POST", "/api/auth/webauthn/register-options", "Auth", "Generate WebAuthn platform passkey registration challenge", {"userId": "rohan_caregiver", "displayName": "Rohan (Caregiver)"}),
    ("POST", "/api/auth/webauthn/register-verify", "Auth", "Verify and store device fingerprint/face passkey", None),
    ("POST", "/api/auth/webauthn/login-options", "Auth", "Generate WebAuthn login challenge", {"rpId": "localhost"}),
    ("POST", "/api/auth/webauthn/login-verify", "Auth", "Verify WebAuthn assertion and issue session", None),
    ("POST", "/api/auth/face/enroll", "Auth", "Enroll camera face profile using Pillow + NumPy descriptor", None),
    ("POST", "/api/auth/face/verify", "Auth", "Verify live face frame cosine similarity against enrolled profile", None),
    ("POST", "/api/auth/demo-login", "Auth", "Issue demo caregiver session token", {"userId": "rohan_caregiver", "displayName": "Rohan (Caregiver)"}),
    ("POST", "/api/auth/logout", "Auth", "Revoke active session token", {}),
    ("POST", "/api/voice/utterance", "Voice", "Process Hinglish utterance, WAV audio, and safety routing", {"parentId": "parent_maa_01", "utterance": "Aaj mandir gayi thi", "slot": "evening"}),
    ("POST", "/api/voice/tts", "Voice", "Synthesize humanoid Hindi audio (Female Swara / Male Madhur or Sarvam Bulbul)", {"text": "Namaste Maa! Aaj aapka din kaisa raha?", "gender": "female"}),
    ("POST", "/voice/incoming", "Voice", "Twilio Voice webhook returning TwiML stream XML", {}),
    ("POST", "/api/voice/incoming", "Voice", "Twilio Voice webhook alias returning TwiML XML", {}),
    ("POST", "/api/drift/simulate-call", "U1 Drift", "Log call features and recompute CUSUM + Ridge + IsolationForest", {"parentId": "parent_maa_01", "affectMode": "calm", "durationSeconds": 120, "voicedSeconds": 75}),
    ("GET", "/api/family/{parent_id}/trend", "U1 Drift", "Get weekly Voice Wellbeing trend card & CUSUM history", None),
    ("POST", "/api/strip/ocr", "U2 Strip OCR", "Extract printed drug name, strength & expiry directly from a strip photo", {"imageBase64": "data:image/png;base64,..."}),
    ("POST", "/api/strip/verify", "U2 Strip OCR", "Deterministic regex + lexicon + exact strength + Laplacian check", {"parentId": "parent_maa_01", "ocrText": "Amlodipine Tablets IP 5 mg EXP Mar 2027", "blurScore": 180, "glareFraction": 0.02}),
    ("GET", "/api/strip/history", "U2 Strip OCR", "List recent pill-strip verification results", None),
    ("GET", "/api/lexicon/search?q=amlo", "U2 Strip OCR", "Autocomplete Indian drug lexicon", None),
    ("GET", "/api/family/parent_maa_01/best-time", "U3 Scheduler", "Read LinUCB 4-arm scores and chosen social slot", None),
    ("PUT", "/api/family/parent_maa_01/best-time", "U3 Scheduler", "Update family override, block/unblock slot, or log reward", {"overrideSlot": None}),
    ("POST", "/api/scheduler/replay", "U3 Scheduler", "Run 50-parent x 30-day offline LinUCB replay benchmark", {"numParents": 50, "days": 30}),
    ("POST", "/api/family/parent_maa_01/schedule", "Medicine", "Add fixed-time medicine to parent schedule (G3)", {"drugName": "Telmisartan", "strengthValue": 40, "strengthUnit": "mg", "timeOfDay": "07:30 AM"}),
    ("DELETE", "/api/family/{parent_id}/schedule/{item_id}", "Medicine", "Deactivate a scheduled medicine item", None),
    ("POST", "/api/digest/generate", "U4 Digest", "Build structured-events-only evening digest with G6 privacy filter", {"parentId": "parent_maa_01"}),
    ("GET", "/api/digests", "U4 Digest", "List generated evening digests", None),
    ("GET", "/webhooks/whatsapp", "U4 Digest", "Meta WhatsApp webhook hub verification", None),
    ("POST", "/webhooks/whatsapp", "U4 Digest", "Process child WhatsApp reply ('call now' / 'stop')", {"parentId": "parent_maa_01", "reply": "call now"}),
    ("POST", "/api/webhooks/whatsapp", "U4 Digest", "Alias for WhatsApp reply processing", {"parentId": "parent_maa_01", "reply": "call now"}),
    ("POST", "/api/escalation/trigger", "U5 Safety", "Trigger distress keyword confirmation (CONFIRM_ASKED)", {"parentId": "parent_maa_01", "phrase": "gir gaya"}),
    ("POST", "/api/escalation/test", "U5 Safety", "Dry-run distress escalation alias", {"parentId": "parent_maa_01", "phrase": "bachao"}),
    ("POST", "/api/escalation/advance", "U5 Safety", "Advance escalation state machine (haan/na/timeout/child_unanswered)", {"escId": "esc_123", "signal": "haan"}),
]


def build_openapi_spec(base_url: str = "http://localhost:3000") -> dict:
    paths: dict[str, dict] = {}
    for method, path, tag, summary, _sample in ENDPOINT_CATALOG:
        clean_path = path.split("?")[0]
        m_lower = method.lower()
        paths.setdefault(clean_path, {})
        paths[clean_path][m_lower] = {
            "tags": [tag],
            "summary": summary,
            "responses": {
                "200": {"description": "Successful JSON/XML response"},
                "401": {"description": "Missing or invalid Bearer token (when REQUIRE_AUTH=true)"},
                "422": {"description": "Pydantic request validation error"},
            },
        }
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "AkelaSaathi API",
            "version": "1.1.0",
            "description": "REST API for AkelaSaathi Hinglish Voice Companion, ML Pipelines (U1-U5), Jobs, and Biometric Auth.",
        },
        "servers": [{"url": base_url}],
        "paths": paths,
    }


def render_api_docs_html() -> str:
    rows = []
    for idx, (m, p, tag, desc, sample) in enumerate(ENDPOINT_CATALOG):
        sample_attr = html.escape(json.dumps(sample)) if sample is not None else ""
        can_try = "{" not in p
        try_btn = (
            f'<button class="try-btn" data-idx="{idx}" data-method="{m}" data-path="{html.escape(p)}" data-body="{sample_attr}">Try</button>'
            if can_try
            else '<span style="color:#6b7280;font-size:12px;">path param</span>'
        )
        rows.append(
            f"""<tr>
              <td><span class="m m-{m.lower()}">{m}</span></td>
              <td><code>{html.escape(p)}</code></td>
              <td>{html.escape(tag)}</td>
              <td>{html.escape(desc)}</td>
              <td>{try_btn}</td>
            </tr>"""
        )

    rows_html = "\n".join(rows)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>AkelaSaathi API Explorer</title>
  <style>
    body {{ font-family: Inter, system-ui, sans-serif; margin: 0; background: #0b0f0e; color: #f3f4f6; padding: 28px; }}
    .wrap {{ max-width: 1180px; margin: 0 auto; }}
    h1 {{ margin: 0 0 6px; }}
    p {{ color: #9ca3af; margin: 0 0 18px; }}
    .actions {{ display: flex; gap: 10px; margin-bottom: 18px; flex-wrap: wrap; align-items: center; }}
    a.btn, button.try-btn {{ background: #0f766e; color: #fff; text-decoration: none; border: none; padding: 7px 13px; border-radius: 8px; font-weight: 600; font-size: 12.5px; cursor: pointer; }}
    button.try-btn:hover, a.btn:hover {{ background: #0d9488; }}
    .runner {{ background: #151c1a; border: 1px solid #26312e; border-radius: 12px; padding: 16px; margin-bottom: 18px; display: none; }}
    .runner.open {{ display: block; }}
    .runner-row {{ display: flex; gap: 10px; flex-wrap: wrap; margin-bottom: 10px; align-items: center; }}
    input, textarea {{ background: #0b0f0e; color: #f3f4f6; border: 1px solid #374541; border-radius: 8px; padding: 8px 10px; font-family: monospace; font-size: 13px; }}
    pre {{ background: #0b0f0e; border: 1px solid #26312e; border-radius: 8px; padding: 12px; overflow: auto; max-height: 280px; font-size: 12.5px; }}
    table {{ width: 100%; border-collapse: collapse; background: #151c1a; border-radius: 12px; overflow: hidden; border: 1px solid #26312e; }}
    th, td {{ padding: 10px 12px; text-align: left; border-bottom: 1px solid #26312e; font-size: 13px; }}
    th {{ background: #111716; color: #9ca3af; font-size: 11.5px; text-transform: uppercase; }}
    .m {{ padding: 3px 8px; border-radius: 6px; font-weight: 700; font-size: 11px; }}
    .m-get {{ background: rgba(59,130,246,.2); color: #60a5fa; }}
    .m-post {{ background: rgba(20,184,166,.2); color: #5eead4; }}
    .m-put {{ background: rgba(245,158,11,.2); color: #fbbf24; }}
    .m-delete {{ background: rgba(239,68,68,.2); color: #f87171; }}
  </style>
</head>
<body>
  <div class="wrap">
    <h1>AkelaSaathi REST API Explorer ({len(ENDPOINT_CATALOG)} Endpoints)</h1>
    <p>Pydantic v2 validated endpoints with X-Request-ID tracing, latency headers, optional Bearer Auth, and live runner.</p>
    <div class="actions">
      <a class="btn" href="/">← Back to AkelaSaathi App</a>
      <a class="btn" href="/api/openapi.json" target="_blank">OpenAPI 3.1 JSON</a>
      <span id="tokenIndicator" style="color:#9ca3af;font-size:12.5px;"></span>
    </div>

    <div id="runnerBox" class="runner">
      <div class="runner-row">
        <strong id="runnerMethod">GET</strong>
        <input id="runnerPath" type="text" style="flex:1;min-width:260px;" />
        <input id="runnerApiKey" type="text" placeholder="Optional X-API-Key (ak_live_...)" style="width:230px;" />
        <button id="execBtn" class="try-btn" type="button">Execute Request</button>
      </div>
      <div id="bodyWrap" style="margin-bottom:10px;">
        <div style="font-size:12px;color:#9ca3af;margin-bottom:4px;">JSON Body:</div>
        <textarea id="runnerBody" rows="3" style="width:100%;"></textarea>
      </div>
      <div id="runnerMeta" style="font-size:12px;color:#5eead4;margin-bottom:6px;"></div>
      <pre id="runnerOut"></pre>
    </div>

    <table>
      <thead><tr><th>Method</th><th>Path</th><th>Module</th><th>Description</th><th>Test</th></tr></thead>
      <tbody>{rows_html}</tbody>
    </table>
  </div>

  <script>
    const token = localStorage.getItem('akelasaathi_auth_token');
    document.getElementById('tokenIndicator').textContent = token ? 'Bearer token detected from app session' : 'No active Bearer token';
    const box = document.getElementById('runnerBox');
    const methodEl = document.getElementById('runnerMethod');
    const pathEl = document.getElementById('runnerPath');
    const bodyEl = document.getElementById('runnerBody');
    const bodyWrap = document.getElementById('bodyWrap');
    const metaEl = document.getElementById('runnerMeta');
    const outEl = document.getElementById('runnerOut');

    document.querySelectorAll('button.try-btn[data-path]').forEach((btn) => {{
      btn.addEventListener('click', () => {{
        const m = btn.dataset.method;
        methodEl.textContent = m;
        pathEl.value = btn.dataset.path;
        bodyEl.value = btn.dataset.body || '';
        bodyWrap.style.display = (m === 'POST' || m === 'PUT') ? 'block' : 'none';
        outEl.textContent = '';
        metaEl.textContent = 'Ready to execute';
        box.classList.add('open');
        box.scrollIntoView({{ behavior: 'smooth', block: 'nearest' }});
      }});
    }});

    document.getElementById('execBtn').addEventListener('click', async () => {{
      const m = methodEl.textContent;
      const p = pathEl.value;
      const headers = {{ 'Content-Type': 'application/json' }};
      if (token) headers['Authorization'] = 'Bearer ' + token;
      const apiKeyVal = document.getElementById('runnerApiKey').value.trim();
      if (apiKeyVal) headers['X-API-Key'] = apiKeyVal;
      const opts = {{ method: m, headers }};
      if ((m === 'POST' || m === 'PUT') && bodyEl.value.trim()) opts.body = bodyEl.value;
      const resp = await fetch(p, opts);
      const text = await resp.text();
      metaEl.textContent = `HTTP ${{resp.status}} · X-Request-ID: ${{resp.headers.get('X-Request-ID') || '-'}} · Latency: ${{resp.headers.get('X-Process-Time-Ms') || '-'}} ms`;
      try {{
        outEl.textContent = JSON.stringify(JSON.parse(text), null, 2);
      }} catch {{
        outEl.textContent = text;
      }}
    }});
  </script>
</body>
</html>"""
