"""Core Hinglish Voice Loop Dialog Manager (Section 5)."""

from __future__ import annotations

import base64
import json
import re
import sqlite3
import uuid
from collections import deque
from datetime import datetime, timezone

import requests

from app.config import AppConfig
from app.db.database import resolve_parent_addressing
from app.ml.audio_features import extract_lexical_features
from app.ml.keyword_spotter import spot_distress_keyword
from app.services.drift_service import record_call_features
from app.services.escalation_machine import trigger_distress_confirmation
from app.services.linucb_scheduler import SOCIAL_ARMS, block_slot
from app.services.tts_service import to_hindi_speech_script
from app.utils.guardrails import enforce_non_clinical_output

# Per-parent recent reply ring buffer to prevent repetitive fallback phrasing
_RECENT_REPLIES: dict[str, deque[str]] = {}

_TOPIC_RULES: list[tuple[re.Pattern[str], str, list[str]]] = [
    (
        re.compile(r"\b(namaste|pranam|hello|hi|good\s*morning|good\s*evening|ram\s*ram|radhe)\b", re.IGNORECASE),
        "calm",
        [
            "Namaste ji! Aapki awaaz sunkar bahut accha laga. Aaj subah aapne chai ya nashta kiya?",
            "Pranam! Main AkelaSaathi bol raha hoon. Aaj aapka mood aur din kaisa shuru hua?",
            "Namaste! Bahut accha laga aapse baat karke. Aaj ghar par sab theek-thaak hai?",
        ],
    ),
    (
        re.compile(r"\b(neend|soya|soyi|sone|sapna|raat\s*ko|uth\s*gayi|uth\s*gaya)\b", re.IGNORECASE),
        "quiet",
        [
            "Raat ko neend poori na ho toh din bhar thakan lagti hai. Kya aaj dopahar mein thoda aaram karne ka mauka mila?",
            "Samajh sakta hoon, neend toot jaaye toh mann bhaari lagta hai. Sone se pehle halka gunguna paani ya dhoodh lena madad karta hai.",
            "Theek se neend aana bahut zaroori hai. Aaj shaam ko halka khana khaake jaldi aaram kijiyega, theek hai?",
        ],
    ),
    (
        re.compile(r"\b(thand|sardi|garmi|dhoop|baarish|mausam|hawa|pankha|barish)\b", re.IGNORECASE),
        "calm",
        [
            "Haan, aajkal mausam kaafi badal raha hai! Apna khayal rakhiye aur mausam ke hisaab se kapde pehniye.",
            "Mausam ka asar tabiyat par turant padta hai. Aaj aapne thodi der balcony ya aangan mein baithne ka samay nikala?",
            "Bilkul sahi kaha, mausam badalte waqt paani aur aaram dono ka dhyaan rakhna zaroori hota hai.",
        ],
    ),
    (
        re.compile(r"\b(thak|thakan|kamzor|kamzori|kamar|ghutn|sar\s*dard|body\s*ache|sust)\b", re.IGNORECASE),
        "quiet",
        [
            "Sunkar chinta hui — agar thakan ya halka dard lag raha hai toh thoda let kar aaram kijiye. Kya main aapke bete ko bata dun ki aapko aaram ki zaroorat hai?",
            "Aap zyada kaam mat kijiye, thodi der baith kar paani pi lijiye. Agar takleef badhe toh doctor ya parivaar se zaroor baat kijiye.",
            "Shareer ko aaram dena zaroori hai. Aaj aapne samay par khana aur paani liya na?",
        ],
    ),
    (
        re.compile(r"\b(chai|nashta|khana|khaana|roti|dal|sabzi|khichdi|bhookh|khaya|khayi|aam|phal|doodh)\b", re.IGNORECASE),
        "calm",
        [
            "Wah, yeh sunkar toh mann khush ho gaya! Ghar ka taaza khana aur chai toh sabse badhiya hota hai. Shaam ko kya banne wala hai?",
            "Bahut accha kiya aapne samay par kha liya! Saath mein din bhar thoda-thoda paani bhi peete rahiyega.",
            "Accha laga jaankar ki aapne kuch accha khaya. Kya aaj koi pasandida cheez bani thi?",
        ],
    ),
    (
        re.compile(r"\b(mandir|puja|pooja|bhajan|park|walk|tahal|baith|akhbar|tv|serial|khabar|padosi)\b", re.IGNORECASE),
        "calm",
        [
            "Kitni acchi baat hai! Aise chhote-chhote niyam din ko bahut khushnuma bana dete hain. Wahan kisi jaan-pehchan wale se mulakat hui?",
            "Wah, sunke accha laga! Aapka mann lagta hai jab aap apni pasand ki cheezein karte hain. Kal ka kya plan hai?",
            "Bahut badhiya! Thodi der bahar ya apni pasand ke kaam mein lagne se mann halka rehta hai.",
        ],
    ),
    (
        re.compile(r"\b(beta|beti|pota|poti|bachhe|ghar|video\s*call|yaad|phone|parivaar)\b", re.IGNORECASE),
        "quiet",
        [
            "Parivaar ki yaad aana bilkul swabhavik hai. Kya main aaj ke evening digest mein likh dun ki aap unse video call par baat karna chahti hain?",
            "Bacchon ko jab pata chalta hai ki aap unhe yaad kar rahi hain toh unhe bhi bahut accha lagta hai. Aap unhe shaam ko call karne ka sandesh bhejna chahengi?",
            "Aapki baat dil ko chhoo gayi. Parivaar door ho tab bhi pyaar paas rehta hai — raat ko unse zaroor baat kijiyega.",
        ],
    ),
    (
        re.compile(r"\b(akela|udas|mann\s*nahi|bore|chup|mann\s*bhaari|tanha)\b", re.IGNORECASE),
        "quiet",
        [
            "Main hoon na aapke saath, aap bilkul akeli nahi hain. Aaj subah se ab tak koi chhoti si baat jo aapko acchi lagi ho, batayengi?",
            "Kabhi-kabhi din thoda shaant aur lamba lagta hai. Chaliye thodi der purane gaane, khane, ya parivaar ki kisi yaad par baat karte hain?",
            "Aap jab chahein mujhse baat kar sakti hain. Kya main aapke bete ko ek pyaara sa sandesh bhej dun ki aaj shaam aapko call karein?",
        ],
    ),
    (
        re.compile(r"\b(shukriya|dhanyavaad|thanks|thank\s*you|accha\s*laga|bye|phir\s*baat)\b", re.IGNORECASE),
        "calm",
        [
            "Aapse baat karke mujhe bhi bahut accha laga! Apna khayal rakhiyega, main kal phir haal-chaal poochhne aaunga.",
            "Bilkul ji, jab bhi mann kare aap baat kar sakti hain. Aaram se rahiye aur samay par paani peete rahiyega.",
            "Dhanyavaad aapka! Shaam ko parivaar ko aapka pyaar bhara update bhej dunga.",
        ],
    ),
]


def _pick_non_repeating(parent_id: str, candidates: list[str]) -> str:
    history = _RECENT_REPLIES.setdefault(parent_id, deque(maxlen=6))
    for option in candidates:
        if option not in history:
            history.append(option)
            return option
    # Rotate if all options appeared recently
    choice = candidates[len(history) % len(candidates)]
    history.append(choice)
    return choice


_MASCULINE_INFLECTIONS = [
    (r"\bkar sakti hain\b", "kar sakte hain"),
    (r"\bchahti hain\b", "chahte hain"),
    (r"\bkar rahi hain\b", "kar rahe hain"),
    (r"\bakeli nahi hain\b", "akele nahi hain"),
    (r"\bchahengi\b", "chahenge"),
    (r"\bbatayengi\b", "batayenge"),
]


def _adapt_hindi_for_parent(text: str, gender: str, salutation: str) -> str:
    """Adapt respectful Hinglish grammar and salutation for female/male elders."""
    out = text
    clean_sal = salutation.strip()
    if clean_sal:
        out = re.sub(r"^Namaste ji!", f"Namaste {clean_sal}!", out)
        out = re.sub(r"^Namaste!", f"Namaste {clean_sal}!", out)
        out = re.sub(r"^Pranam!", f"Pranam {clean_sal}!", out)
    if gender == "male":
        for pattern, replacement in _MASCULINE_INFLECTIONS:
            out = re.sub(pattern, replacement, out)
    return out


def _load_recent_turns(db: sqlite3.Connection, parent_id: str, limit: int = 8) -> list[dict[str, str]]:
    rows = db.execute(
        "SELECT role, content, topic FROM conversation_turns WHERE parent_id = ? ORDER BY rowid DESC LIMIT ?",
        (parent_id, limit),
    ).fetchall()
    return [{"role": r["role"], "content": r["content"], "topic": r["topic"]} for r in reversed(rows)]


def _save_turn_pair(
    db: sqlite3.Connection,
    parent_id: str,
    user_text: str,
    assistant_text: str,
    topic: str,
) -> None:
    now = datetime.now(timezone.utc).isoformat()
    db.executemany(
        "INSERT INTO conversation_turns (turn_id, parent_id, role, content, topic, ts) VALUES (?, ?, ?, ?, ?, ?)",
        [
            (f"trn_{uuid.uuid4().hex[:10]}", parent_id, "user", user_text, topic, now),
            (f"trn_{uuid.uuid4().hex[:10]}", parent_id, "assistant", assistant_text, topic, now),
        ],
    )
    db.commit()


def _extract_focus_item(text: str) -> str | None:
    stop = {
        "aaj", "maine", "mera", "meri", "mere", "haan", "nahi", "nahin", "thoda", "thodi",
        "bahut", "karna", "raha", "rahi", "rahe", "hoon", "hain", "gaya", "gayi", "gaye",
        "wala", "wali", "wale", "baat", "theek", "accha", "acha", "achha", "kuch", "aur",
        "bhi", "toh", "liye", "saath", "mein", "par", "se", "ko", "ki", "ka", "ke", "tha", "thi",
        "khaya", "khayi", "piya", "kiya", "liya", "diya", "lagaya", "lagayi", "bana", "bani", "banaya",
    }
    words = [w for w in re.findall(r"[A-Za-z]+", text) if len(w) > 3 and w.lower() not in stop]
    return words[-1] if words else None


def _build_local_hinglish_reply(
    parent_id: str,
    text: str,
    *,
    parent_gender: str = "female",
    parent_salutation: str = "Maa",
    history: list[dict[str, str]] | None = None,
    child_name: str = "Beta",
) -> tuple[str, str, str]:
    """
    Stateful, multi-turn local Hinglish engine used when no LLM API key is configured.
    Tracks recent turns and follows up naturally on what the elder just said.
    """
    history = history or []
    lower = text.lower().strip()
    prev_bot = next((h for h in reversed(history) if h["role"] == "assistant"), None)
    prev_user = next((h for h in reversed(history) if h["role"] == "user"), None)
    prev_topic = (prev_bot or {}).get("topic", "")
    prev_bot_lower = ((prev_bot or {}).get("content", "") or "").lower()

    # 1. Direct questions about AkelaSaathi itself / light entertainment
    if re.search(r"\b(tum\s+kaun|kaun\s+ho|tumhara\s+naam|who\s+are\s+you|kaise\s+ho|aap\s+kaise|kaisa\s+hai\s+tu)\b", lower):
        reply = (
            f"Main bilkul theek hoon {parent_salutation}, aapki awaaz sunkar din aur accha ho gaya! "
            "Main aapka AkelaSaathi hoon — jab chahein baat kar sakte hain. Abhi aap aaram kar rahe the kya?"
            if parent_gender == "male"
            else f"Main bilkul theek hoon {parent_salutation}, aapki awaaz sunkar din aur accha ho gaya! "
            "Main aapka AkelaSaathi hoon — jab chahein baat kar sakti hain. Abhi aap aaram kar rahi thi kya?"
        )
        return reply, "calm", "companion_intro"

    if re.search(r"\b(kahani|joke|hasao|chutkula|bhajan|gaana|sunao)\b", lower):
        choices = [
            f"Bilkul {parent_salutation}! Purani kahawat hai ki subah ki ek muskaan aur adrak wali chai aadhi thakan door kar deti hai — aapko kaunsi purani film ke gaane sabse pasand hain?",
            f"Zaroor {parent_salutation}! Aajkal har ghar mein phone aa gaye, par saamne baithkar chai peene wali baat hi alag hoti hai — bachpan ka kaunsi pasandida mithai yaad aati hai?",
        ]
        return _adapt_hindi_for_parent(_pick_non_repeating(parent_id, choices), parent_gender, parent_salutation), "calm", "story_music"

    # 2. Follow-up handling anchored to AkelaSaathi's previous question
    is_short_reply = len(lower.split()) <= 8
    is_yes = bool(re.search(r"\b(haan|ha|yes|bilkul|zaroor|ji|pi\s*li|kha\s*liya|kha\s*li|kiya|kar\s*do|bhej\s*do|theek)\b", lower))
    is_no = bool(re.search(r"\b(nahi|nahin|na|nope|abhi\s*nahi|rehne\s*do|mat\s*bhejo)\b", lower))

    if prev_bot and is_short_reply:
        if ("sandesh" in prev_bot_lower or "bata dun" in prev_bot_lower or "video call" in prev_bot_lower) and (is_yes or is_no):
            if is_yes:
                return (
                    _adapt_hindi_for_parent(
                        f"Ji bilkul {parent_salutation}, maine {child_name} ke shaam wale update mein likh diya hai ki aap unse baat karna chahti hain. Tab tak aaram se rahiye.",
                        parent_gender,
                        parent_salutation,
                    ),
                    "calm",
                    "family_followup_yes",
                )
            return (
                _adapt_hindi_for_parent(
                    f"Koi baat nahi {parent_salutation}, main abhi koi sandesh nahi bhejunga. Aaj aap ghar par aur kya kar rahi hain?",
                    parent_gender,
                    parent_salutation,
                ),
                "calm",
                "family_followup_no",
            )

        if ("chai" in prev_bot_lower or "nashta" in prev_bot_lower or "khana" in prev_bot_lower or "banne" in prev_bot_lower) and (is_yes or is_no or len(lower.split()) <= 5):
            dish = _extract_focus_item(text)
            if is_no:
                return (
                    f"Achha {parent_salutation}, abhi thodi der mein halka kuch kha lijiye aur gunguna paani pi lijiyega. Khaane mein aaj kya pasand rahega?",
                    "calm",
                    "meal_followup",
                )
            if dish:
                return (
                    f"Wah, {dish} sunkar toh mann khush ho gaya! Ghar ke bane {dish} ka swaad hi alag hota hai, {parent_salutation}. Aaj shaam ko thoda walk ya baithak ka kya plan hai?",
                    "calm",
                    "meal_followup",
                )
            return (
                f"Bahut accha kiya {parent_salutation}, samay par chai-nashta lene se din bhar furti rehti hai! Aaj kisi padosi ya parivaar wale se baat hui?",
                "calm",
                "meal_followup",
            )

        if ("neend" in prev_bot_lower or "aaram" in prev_bot_lower) and (is_yes or is_no):
            if is_yes:
                return (
                    f"Bahut badhiya {parent_salutation}, thoda aaram mil jaaye toh shareer ko taazgi lagti hai. Ab chai ya paani ka samay ho raha hai na?",
                    "calm",
                    "sleep_followup",
                )
            return (
                f"Chinta mat kijiye {parent_salutation}, aaj raat ko halka khana aur thodi der shant sangeet sunne se neend behtar aati hai. Kya aaj kamar ya ghutno mein toh dard nahi?",
                "quiet",
                "sleep_followup",
            )

    # 3. Topic rules (weave mentioned item when present + pivot smoothly if topic repeats)
    for pattern, affect_mode, variants in _TOPIC_RULES:
        if pattern.search(text):
            topic_key = pattern.pattern[:28]
            focus = _extract_focus_item(text)
            if focus and "chai|nashta" in topic_key and focus.lower() not in {"khaya", "khayi", "khana", "khaana", "nashta", "chai"}:
                dish_reply = (
                    f"Wah, {focus} sunkar toh mann khush ho gaya {parent_salutation}! Ghar ke bane {focus} ka swaad hi alag hota hai. "
                    "Din bhar thoda-thoda paani bhi peete rahiyega!"
                )
                return _adapt_hindi_for_parent(dish_reply, parent_gender, parent_salutation), affect_mode, topic_key
            if prev_topic == topic_key and focus:
                follow = (
                    f"Achha, {focus} wali baat sunkar accha laga {parent_salutation}! Iske alawa aaj ghar par aur koi khaas baat hui kya?"
                )
                return _adapt_hindi_for_parent(follow, parent_gender, parent_salutation), affect_mode, topic_key
            chosen = _pick_non_repeating(parent_id, variants)
            return _adapt_hindi_for_parent(chosen, parent_gender, parent_salutation), affect_mode, topic_key

    # 4. Stateful reflection connecting prior user turns when available
    topic_word = _extract_focus_item(text)
    if topic_word:
        prior_ref = ""
        if prev_user and prev_user["content"] != text:
            prior_word = _extract_focus_item(prev_user["content"])
            if prior_word and prior_word.lower() != topic_word.lower():
                prior_ref = f"Abhi aapne {prior_word} ki baat ki aur ab '{topic_word}' — "
        reflections = [
            f"{prior_ref}Aapne '{topic_word}' ke baare mein bataya {parent_salutation}, mujhe sunna bahut accha lagta hai. Iske baare mein thoda aur batayengi?",
            f"'{topic_word}' wali baat sunkar accha laga {parent_salutation}! Uske baad aapne aaj ka baaki samay kaise bitaya?",
            f"Bahut badhiya {parent_salutation}, '{topic_word}' par aapka tajurba bilkul sahi hai. Kya shaam ko {child_name} se baat karne ka mann hai?",
        ]
        chosen = _pick_non_repeating(parent_id, reflections)
        return _adapt_hindi_for_parent(chosen, parent_gender, parent_salutation), "calm", "dynamic_reflection"

    generic = [
        f"Ji {parent_salutation}, main poore dhyaan se sun raha hoon. Aaj dopahar aapne kaise bitayi?",
        f"Bahut accha, baat karte rahiye {parent_salutation}! Aaj kisi padosi ya rishtedaar se baat hui kya?",
        f"Samajh gaya {parent_salutation}. Aaj shaam ke liye aapka kya plan hai — chai ya thodi sair?",
    ]
    chosen = _pick_non_repeating(parent_id, generic)
    return _adapt_hindi_for_parent(chosen, parent_gender, parent_salutation), "calm", "general_checkin"


def _generate_live_llm_reply(
    config: AppConfig,
    *,
    history: list[dict[str, str]],
    user_text: str,
    parent_salutation: str,
    parent_gender: str,
    child_name: str,
) -> tuple[str | None, str]:
    """
    Calls configured live LLM provider (Sarvam-105B -> Groq Llama-3.3-70B -> Gemini 2.5 Flash)
    with multi-turn conversation history.
    """
    grammar_hint = (
        "masculine respectful ('sakte', 'rahe', 'batayenge', 'akele')"
        if parent_gender == "male"
        else "feminine respectful ('sakti', 'rahi', 'batayengi', 'akeli')"
    )
    system_prompt = (
        f"You are AkelaSaathi, a warm, caring Hinglish voice companion for an Indian elder addressed respectfully as '{parent_salutation}' "
        f"(family contact: {child_name}). "
        f"Respond naturally in 1-2 short, conversational Hinglish sentences using 'aap' and {grammar_hint} Hindi grammar. "
        "Remember what the elder said in earlier turns, ask at most one gentle follow-up question, "
        "NEVER give medical dosing advice, and NEVER output clinical/diagnostic labels such as depressed, lonely, anxiety, or dementia."
    )
    chat_messages = [{"role": "system", "content": system_prompt}]
    for h in history[-8:]:
        role = "assistant" if h["role"] == "assistant" else "user"
        chat_messages.append({"role": role, "content": h["content"]})
    chat_messages.append({"role": "user", "content": user_text})

    # 1. Sarvam-105B
    if config.sarvam.configured and config.sarvam.secret:
        try:
            resp = requests.post(
                "https://api.sarvam.ai/v1/chat/completions",
                headers={"Content-Type": "application/json", "api-subscription-key": config.sarvam.secret},
                json={"model": "sarvam-105b", "messages": chat_messages, "max_tokens": 110, "temperature": 0.65},
                timeout=8,
            )
            if resp.ok:
                txt = resp.json().get("choices", [{}])[0].get("message", {}).get("content")
                if txt:
                    return txt.strip(), "sarvam_105b_live"
        except Exception:
            pass

    # 2. Groq Llama-3.3-70B
    if config.groq.configured and config.groq.secret:
        try:
            resp = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {config.groq.secret}"},
                json={"model": "llama-3.3-70b-versatile", "messages": chat_messages, "max_tokens": 120, "temperature": 0.65},
                timeout=8,
            )
            if resp.ok:
                txt = resp.json().get("choices", [{}])[0].get("message", {}).get("content")
                if txt:
                    return txt.strip(), "groq_llama_live"
        except Exception:
            pass

    # 3. Google Gemini 2.5 Flash
    if config.gemini.configured and config.gemini.secret:
        try:
            contents = [
                {
                    "role": "model" if m["role"] == "assistant" else "user",
                    "parts": [{"text": m["content"]}],
                }
                for m in chat_messages[1:]
            ]
            resp = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={config.gemini.secret}",
                headers={"Content-Type": "application/json"},
                json={
                    "system_instruction": {"parts": [{"text": system_prompt}]},
                    "contents": contents,
                    "generationConfig": {"maxOutputTokens": 120, "temperature": 0.65},
                },
                timeout=8,
            )
            if resp.ok:
                cands = resp.json().get("candidates", [])
                if cands:
                    parts = cands[0].get("content", {}).get("parts", [])
                    txt = "".join(p.get("text", "") for p in parts).strip()
                    if txt:
                        return txt, "gemini_flash_live"
        except Exception:
            pass

    return None, "stateful_hinglish_engine"


def handle_parent_utterance(
    db: sqlite3.Connection,
    parent_id: str,
    *,
    utterance: str = "",
    slot: str = "evening",
    duration_seconds: int = 95,
    audio_base64: str | None = None,
    config: AppConfig,
) -> dict[str, object]:
    text = str(utterance or "").strip()
    lower = text.lower()
    now = datetime.now(timezone.utc).isoformat()

    # 1. Always-on DS-CNN Distress Keyword Spotter (highest priority)
    distress = spot_distress_keyword(text)
    if distress["hit"]:
        confirmation = trigger_distress_confirmation(db, parent_id, str(distress["keyword"]), float(distress["score"]))
        return {
            "intent": "distress_detected",
            "reply": confirmation["spokenPrompt"],
            "escalation": confirmation,
            "sarvamMode": "sarvam_live" if config.sarvam.configured else "local_hinglish_engine",
            "guardrails": ["G8", "G10"],
        }

    # 2. Privacy hold-back ("ye mat batana") -> G6
    if re.search(r"\b(mat\s*batana|kisi\s*ko\s*nahi|share\s*mat|chup\s*rakhna)\b", lower):
        db.execute(
            "INSERT INTO events (event_id, parent_id, type, payload_json, ts, shareable) VALUES (?, ?, 'hold_back', ?, ?, 0)",
            (f"evt_{uuid.uuid4().hex[:8]}", parent_id, json.dumps({"item_ref": text}), now),
        )
        db.commit()
        reply = "Bilkul theek hai, main yeh baat aapke parivaar ke digest mein nahi bhejunga. Aap aaram se bataiye, aur kya haal hai?"
        return {
            "intent": "privacy_hold_back",
            "reply": reply,
            "speechText": to_hindi_speech_script(reply),
            "sarvamMode": "sarvam_live" if config.sarvam.configured else "local_hinglish_engine",
            "guardrails": ["G6", "G10"],
        }

    # 3. Consent withdrawal -> G6
    if re.search(r"\b(consent\s*wapas|digest\s*band|record\s*mat|feature\s*band)\b", lower):
        db.execute(
            "INSERT INTO consents (consent_id, parent_id, scope, granted, granted_at, withdrawn_at, script_version) VALUES (?, ?, 'digest', 0, ?, ?, 'voice-request')",
            (f"con_{uuid.uuid4().hex[:8]}", parent_id, now, now),
        )
        db.commit()
        reply = "Samajh gaya. Maine daily digest bhejna band kar diya hai. Jab chahein phir shuru kar sakte hain."
        return {
            "intent": "consent_withdrawn",
            "reply": reply,
            "speechText": to_hindi_speech_script(reply),
            "sarvamMode": "sarvam_live" if config.sarvam.configured else "local_hinglish_engine",
            "guardrails": ["G6", "G10"],
        }

    # 4. Slot block ("mat bulao") -> U3
    if re.search(r"\b(mat\s*bulao|phone\s*mat\s*karna|mat\s*lagana)\b", lower):
        target_arm = "morning"
        if "dopahar" in lower or "afternoon" in lower:
            target_arm = "afternoon"
        elif "raat" in lower or "late" in lower:
            target_arm = "late_evening"
        elif "shaam" in lower or "evening" in lower:
            target_arm = "evening"

        block_slot(db, parent_id, target_arm, "parent")
        label = next((a["label"] for a in SOCIAL_ARMS if a["id"] == target_arm), target_arm)
        reply = f"Ji bilkul, ab main aapko {label} ke samay social call nahi karunga. Kya shaam ko baat karna theek rahega?"
        return {
            "intent": "slot_blocked",
            "blockedSlot": target_arm,
            "reply": reply,
            "speechText": to_hindi_speech_script(reply),
            "sarvamMode": "sarvam_live" if config.sarvam.configured else "local_hinglish_engine",
            "guardrails": ["G3", "G10"],
        }

    # 5. Strip verification command ("dawai check karo") -> U2
    if re.search(r"\b(dawai\s*check|strip\s*check|goli\s*check|photo\s*dekho)\b", lower):
        reply = "Haan ji, camera khul gaya hai. Strip ko seedha rakhiye aur ek saaf photo lijiye."
        return {
            "intent": "open_strip_camera",
            "openCamera": True,
            "reply": reply,
            "speechText": to_hindi_speech_script(reply),
            "sarvamMode": "sarvam_live" if config.sarvam.configured else "local_hinglish_engine",
            "guardrails": ["G2", "G10"],
        }

    # 6. Medicine confirmation ("dawai le li")
    if re.search(r"\b(dawai\s*le\s*li|goli\s*kha\s*li|medicine\s*taken)\b", lower):
        med = db.execute("SELECT * FROM medicine_schedule WHERE parent_id = ? AND active = 1 LIMIT 1", (parent_id,)).fetchone()
        if med:
            db.execute(
                "INSERT INTO events (event_id, parent_id, type, payload_json, ts, shareable) VALUES (?, ?, 'medicine_confirmed', ?, ?, 1)",
                (
                    f"evt_{uuid.uuid4().hex[:8]}",
                    parent_id,
                    json.dumps({"item_id": med["item_id"], "drug_name": f"{med['drug_name']} {med['strength_value']:g} {med['strength_unit']}", "how": "voice"}),
                    now,
                ),
            )
            db.commit()
        reply = "Bahut badhiya! Samay par dawai lena achhi baat hai. Aaj aapne paani theek se piya?"
        return {
            "intent": "medicine_confirmed",
            "reply": reply,
            "speechText": to_hindi_speech_script(reply),
            "sarvamMode": "sarvam_live" if config.sarvam.configured else "local_hinglish_engine",
            "guardrails": ["G10"],
        }

    # 7. Medical advice guardrail -> G1 / G2 / G4
    if re.search(r"\b(dose\s*badha|kaunsi\s*dawai\s*lun|bimar|tablet\s*change|doctor)\b", lower):
        reply = "Yeh doctor se poochhna theek rahega, main dawai ki salah nahi de sakta. Kya main aapke bete/beti ko phone laga dun?"
        return {
            "intent": "medical_handoff",
            "reply": reply,
            "speechText": to_hindi_speech_script(reply),
            "sarvamMode": "sarvam_live" if config.sarvam.configured else "local_hinglish_engine",
            "guardrails": ["G1", "G2", "G4", "G10"],
        }

    # 8. Social Hinglish conversation + optional real WAV acoustic extraction
    wav_bytes = None
    if audio_base64:
        try:
            raw_b64 = audio_base64.split(",", 1)[1] if "," in audio_base64 else audio_base64
            wav_bytes = base64.b64decode(raw_b64)
        except Exception:
            wav_bytes = None

    parent_row = db.execute("SELECT name, gender, salutation FROM parents WHERE parent_id = ?", (parent_id,)).fetchone()
    parent_gender, parent_salutation = resolve_parent_addressing(parent_row)
    child_row = db.execute(
        "SELECT name FROM family_members WHERE parent_id = ? AND role = 'child' ORDER BY priority ASC LIMIT 1",
        (parent_id,),
    ).fetchone()
    child_name = child_row["name"] if child_row else "Beta"
    history = _load_recent_turns(db, parent_id, limit=8)

    local_reply, affect_mode, matched_topic = _build_local_hinglish_reply(
        parent_id,
        text,
        parent_gender=parent_gender,
        parent_salutation=parent_salutation,
        history=history,
        child_name=child_name,
    )
    feat_result = record_call_features(
        db,
        parent_id,
        slot=slot,
        duration_seconds=duration_seconds,
        voiced_seconds=round(duration_seconds * 0.65),
        snr_db=22.0,
        clipping_ratio=0.0,
        transcript=text,
        affect_mode=affect_mode,
        wav_bytes=wav_bytes,
    )

    raw_reply, sarvam_mode = _generate_live_llm_reply(
        config,
        history=history,
        user_text=text,
        parent_salutation=parent_salutation,
        parent_gender=parent_gender,
        child_name=child_name,
    )

    if not raw_reply:
        raw_reply = local_reply

    sanitized_reply, redacted = enforce_non_clinical_output(raw_reply)
    lexical = extract_lexical_features(text)
    _save_turn_pair(db, parent_id, text, sanitized_reply, matched_topic)

    db.execute(
        "INSERT INTO events (event_id, parent_id, type, payload_json, ts, shareable) VALUES (?, ?, 'call_completed', ?, ?, 1)",
        (
            f"evt_{uuid.uuid4().hex[:8]}",
            parent_id,
            json.dumps({"duration_s": duration_seconds, "slot": slot, "quality_ok": feat_result["quality"]["qualityOk"], "acoustic_source": feat_result.get("acousticSource", "simulated")}),
            now,
        ),
    )
    db.commit()

    return {
        "intent": "social_chat",
        "matchedTopic": matched_topic,
        "reply": sanitized_reply,
        "speechText": to_hindi_speech_script(sanitized_reply),
        "guardrailRedacted": redacted,
        "sarvamMode": sarvam_mode,
        "acousticSource": feat_result.get("acousticSource", "simulated"),
        "lexicalFeatures": lexical,
        "affectSideChannel": feat_result["affectSideChannel"],
        "callQuality": feat_result["quality"],
        "driftStatus": feat_result["driftReport"]["status"],
        "guardrails": ["G1", "G10"],
    }
