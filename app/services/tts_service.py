"""Human-like Hindi/Hinglish Text-to-Speech Service (Sarvam Bulbul + Edge Neural hi-IN + Browser fallback)."""

from __future__ import annotations

import asyncio
import base64
import re
import requests

from app.config import AppConfig

try:
    import edge_tts  # type: ignore
except Exception:
    edge_tts = None

# Common Hinglish -> Devanagari phonetic mapping so Hindi neural voices pronounce naturally
_HINGLISH_TO_DEVANAGARI = [
    (r"\bakelasaathi\b", "अकेलासाथी"),
    (r"\bnamaste\b", "नमस्ते"),
    (r"\bpranam\b", "प्रणाम"),
    (r"\bmaa\b", "माँ"),
    (r"\bpapa\b", "पापा"),
    (r"\bbabaji\b", "बाबाजी"),
    (r"\bdadaji\b", "दादाजी"),
    (r"\bnanaji\b", "नानाजी"),
    (r"\bji\b", "जी"),
    (r"\bmain\b", "मैं"),
    (r"\bhoon\b", "हूँ"),
    (r"\bhain\b", "हैं"),
    (r"\bhai\b", "है"),
    (r"\bho\b", "हो"),
    (r"\btha\b", "था"),
    (r"\bthi\b", "थी"),
    (r"\bthe\b", "थे"),
    (r"\baap\b", "आप"),
    (r"\baapka\b", "आपका"),
    (r"\baapki\b", "आपकी"),
    (r"\baapke\b", "आपके"),
    (r"\baapse\b", "आपसे"),
    (r"\baapne\b", "आपने"),
    (r"\bhum\b", "हम"),
    (r"\byeh\b", "यह"),
    (r"\bwoh\b", "वह"),
    (r"\bunhe\b", "उन्हें"),
    (r"\bunse\b", "उनसे"),
    (r"\bmera\b", "मेरा"),
    (r"\bmeri\b", "मेरी"),
    (r"\bmere\b", "मेरे"),
    (r"\bmujhe\b", "मुझे"),
    (r"\bbol raha\b", "बोल रहा"),
    (r"\bbol rahi\b", "बोल रही"),
    (r"\bsun raha\b", "सुन रहा"),
    (r"\bsoch raha\b", "सोच रहा"),
    (r"\baaj\b", "आज"),
    (r"\bkal\b", "कल"),
    (r"\baajkal\b", "आजकल"),
    (r"\bsubah\b", "सुबह"),
    (r"\bdopahar\b", "दोपहर"),
    (r"\bshaam\b", "शाम"),
    (r"\braat\b", "रात"),
    (r"\bdin\b", "दिन"),
    (r"\bkaisa\b", "कैसा"),
    (r"\bkaise\b", "कैसे"),
    (r"\bkaisi\b", "कैसी"),
    (r"\bkya\b", "क्या"),
    (r"\bkyun\b", "क्यों"),
    (r"\bkaun\b", "कौन"),
    (r"\bkab\b", "कब"),
    (r"\bkahan\b", "कहाँ"),
    (r"\btheek\b", "ठीक"),
    (r"\btheek-thaak\b", "ठीक-ठाक"),
    (r"\bachha\b|\baccha\b|\bachhi\b|\bacchi\b", "अच्छा"),
    (r"\bbahut\b", "बहुत"),
    (r"\bbadiya\b|\bbadhiya\b", "बढ़िया"),
    (r"\bkhush\b", "खुश"),
    (r"\bkhushnuma\b", "ख़ुशनुमा"),
    (r"\bshukriya\b|\bdhanyavaad\b", "धन्यवाद"),
    (r"\bbilkul\b", "बिल्कुल"),
    (r"\bkripya\b", "कृपया"),
    (r"\bdawai\b", "दवाई"),
    (r"\bgoli\b", "गोली"),
    (r"\bstrip\b", "स्ट्रिप"),
    (r"\bexpiry\b", "एक्सपायरी"),
    (r"\bkehti\b", "कहती"),
    (r"\blikha\b", "लिखा"),
    (r"\bmatch karti\b", "मैच करती"),
    (r"\bschedule\b", "शेड्यूल"),
    (r"\bmein\b", "में"),
    (r"\bpar\b", "पर"),
    (r"\bse\b", "से"),
    (r"\bko\b", "को"),
    (r"\bke\b", "के"),
    (r"\bki\b", "की"),
    (r"\bka\b", "का"),
    (r"\baur\b", "और"),
    (r"\blekin\b", "लेकिन"),
    (r"\btoh\b", "तो"),
    (r"\bna\b", "ना"),
    (r"\bhaan\b", "हाँ"),
    (r"\bnahi\b", "नहीं"),
    (r"\bmat\b", "मत"),
    (r"\bkaro\b", "करो"),
    (r"\bkar\b", "कर"),
    (r"\bkijiye\b|\bkijiyega\b", "कीजिए"),
    (r"\bbataiye\b|\bbatayengi\b|\bbatayenge\b", "बताइए"),
    (r"\bsakte\b", "सकते"),
    (r"\bsakti\b", "सकती"),
    (r"\bchahte\b", "चाहते"),
    (r"\bchahti\b", "चाहती"),
    (r"\bchahenge\b", "चाहेंगे"),
    (r"\bchahengi\b", "चाहेंगी"),
    (r"\bbata\b", "बता"),
    (r"\bbaat\b", "बात"),
    (r"\bchaliye\b", "चलिए"),
    (r"\bsamajh gaya\b", "समझ गया"),
    (r"\bsunkar\b|\bsunke\b", "सुनकर"),
    (r"\bsunna\b", "सुनना"),
    (r"\blaga\b", "लगा"),
    (r"\blagi\b", "लगी"),
    (r"\blagta\b", "लगता"),
    (r"\bpaani\b", "पानी"),
    (r"\bchai\b", "चाय"),
    (r"\bkhana\b|\bkhaana\b", "खाना"),
    (r"\bkhaya\b|\bkhaaya\b", "खाया"),
    (r"\bnashta\b", "नाश्ता"),
    (r"\bdhoodh\b|\bdoodh\b", "दूध"),
    (r"\bmandir\b", "मंदिर"),
    (r"\bghar\b", "घर"),
    (r"\bparivaar\b", "परिवार"),
    (r"\bbeta\b", "बेटा"),
    (r"\bbeti\b", "बेटी"),
    (r"\bbete\b", "बेटे"),
    (r"\bbacchon\b|\bbachhe\b", "बच्चों"),
    (r"\bpadosi\b", "पड़ोसी"),
    (r"\brishtedaar\b", "रिश्तेदार"),
    (r"\bneend\b", "नींद"),
    (r"\baaram\b", "आराम"),
    (r"\bthakan\b", "थकान"),
    (r"\bdard\b", "दर्द"),
    (r"\bhalka\b|\bhalka-phulka\b", "हल्का"),
    (r"\bthoda\b|\bthodi\b", "थोड़ा"),
    (r"\bder\b", "देर"),
    (r"\bphone\b", "फ़ोन"),
    (r"\blaga dun\b", "लगा दूँ"),
    (r"\bbhejunga\b", "भेजूँगा"),
    (r"\bbhej\b", "भेज"),
    (r"\bkarunga\b", "करूँगा"),
    (r"\bdoctor\b", "डॉक्टर"),
    (r"\bpoochhna\b", "पूछना"),
    (r"\bsalah\b", "सलाह"),
    (r"\bmausam\b", "मौसम"),
    (r"\bthand\b", "ठंड"),
    (r"\bsardi\b", "सर्दी"),
    (r"\bgarmi\b", "गर्मी"),
    (r"\bbaarish\b|\bbarish\b", "बारिश"),
    (r"\bdhoop\b", "धूप"),
    (r"\bmann\b", "मन"),
    (r"\bshaant\b", "शांत"),
    (r"\bakela\b", "अकेला"),
    (r"\bakeli\b", "अकेली"),
    (r"\bakele\b", "अकेले"),
    (r"\bsaath\b", "साथ"),
    (r"\byahin\b", "यहीं"),
    (r"\bsavdhaan\b", "सावधान"),
    (r"\bnikal chuki\b", "निकल चुकी"),
    (r"\bturants?\b|\bturant\b", "तुरंत"),
    (r"\bmadad\b", "मदद"),
    (r"\bchahiye\b", "चाहिए"),
    (r"\bbolo\b|\bboliye\b", "बोलिए"),
    (r"\brakhna\b|\brakhiye\b|\brakhiyega\b", "रखिए"),
    (r"\bseedha\b", "सीधा"),
    (r"\bsaaf\b", "साफ़"),
    (r"\bphoto\b", "फ़ोटो"),
    (r"\blijiye\b", "लीजिए"),
    (r"\bkhul gaya\b", "खुल गया"),
    (r"\bchinta\b", "चिंता"),
    (r"\bsamajh\b", "समझ"),
    (r"\bkhayal\b", "ख़याल"),
    (r"\bkarne\b", "करने"),
    (r"\bkarte\b", "करते"),
    (r"\bguzra\b", "गुज़रा"),
    (r"\bpiya\b", "पिया"),
    (r"\bjaankar\b", "जानकर"),
    (r"\bdekhiye\b|\bdikha\b|\bdikh\b", "दिख"),
    (r"\bsirf\b", "सिर्फ़"),
    (r"\bsunai\b", "सुनाई"),
    (r"\bdiya\b", "दिया"),
    (r"\btassalli\b", "तसल्ली"),
    (r"\bbaithe\b|\bbaithiye\b|\bbaithne\b", "बैठने"),
    (r"\bsamne\b|\bsamay\b", "समय"),
    (r"\bgaya\b", "गया"),
    (r"\bgayi\b", "गयी"),
    (r"\bgaye\b", "गये"),
    (r"\braha\b", "रहा"),
    (r"\brahi\b", "रही"),
    (r"\brahe\b", "रहे"),
    (r"\bmg\b", "एमजी"),
    (r"\bmcg\b", "एमसीजी"),
]

_EDGE_VOICE_BY_GENDER = {
    "female": "hi-IN-SwaraNeural",
    "male": "hi-IN-MadhurNeural",
}

_SARVAM_SPEAKER_BY_GENDER = {
    "female": "anushka",
    "male": "abhilash",
}


def to_hindi_speech_script(hinglish_text: str) -> str:
    """
    Converts Roman-script Hinglish into natural Devanagari-mixed Hindi speech text so
    hi-IN neural voices pronounce Hindi words with authentic Indian cadence.
    """
    out = str(hinglish_text or "").strip()
    if not out:
        return ""
    for pattern, dev in _HINGLISH_TO_DEVANAGARI:
        out = re.sub(pattern, dev, out, flags=re.IGNORECASE)
    out = out.replace(" — ", ", ").replace("...", "।")
    return out


async def _synthesize_edge_neural_async(speech_text: str, voice_name: str, rate_str: str) -> bytes:
    comm = edge_tts.Communicate(speech_text, voice_name, rate=rate_str)
    chunks = []
    async for chunk in comm.stream():
        if chunk.get("type") == "audio":
            chunks.append(chunk["data"])
    return b"".join(chunks)


def synthesize_hindi_speech(
    text: str,
    config: AppConfig,
    *,
    gender: str = "female",
    speaker: str | None = None,
    pace: float = 0.96,
    enable_edge_network: bool = True,
) -> dict[str, object]:
    """
    Synthesizes natural humanoid Indian Hindi speech:
      1. Sarvam Bulbul TTS (when SARVAM_API_KEY is configured)
      2. Edge Neural hi-IN Voices via edge-tts (SwaraNeural Female / MadhurNeural Male, zero key required)
      3. Devanagari speechText fallback for offline environments
    """
    clean_gender = "male" if str(gender).lower() == "male" else "female"
    speech_text = to_hindi_speech_script(text)
    sarvam_speaker = speaker or _SARVAM_SPEAKER_BY_GENDER[clean_gender]
    edge_voice = _EDGE_VOICE_BY_GENDER[clean_gender]

    # 1. Sarvam Bulbul TTS when SARVAM_API_KEY is set
    if config.sarvam.configured and config.sarvam.secret:
        try:
            resp = requests.post(
                "https://api.sarvam.ai/text-to-speech",
                headers={
                    "Content-Type": "application/json",
                    "api-subscription-key": config.sarvam.secret,
                },
                json={
                    "inputs": [speech_text[:500]],
                    "target_language_code": "hi-IN",
                    "speaker": sarvam_speaker,
                    "model": "bulbul:v2",
                    "pace": pace,
                    "loudness": 1.15,
                    "enable_preprocessing": True,
                },
                timeout=12,
            )
            if resp.ok:
                audios = resp.json().get("audios") or []
                if audios:
                    return {
                        "mode": "sarvam_bulbul_live",
                        "configured": True,
                        "gender": clean_gender,
                        "voiceName": f"Sarvam Bulbul ({sarvam_speaker})",
                        "audioBase64": audios[0],
                        "mimeType": "audio/wav",
                        "speechText": speech_text,
                    }
        except Exception:
            pass

    # 2. Free studio-grade Humanoid Hindi Neural TTS (SwaraNeural Female / MadhurNeural Male)
    import os
    import threading

    offline_tts = os.environ.get("AKELASAATHI_OFFLINE_TTS", "").strip().lower() in {"1", "true", "yes"}
    if enable_edge_network and not offline_tts and edge_tts is not None and speech_text:
        try:
            pct = int(round((pace - 1.0) * 100))
            rate_str = f"{pct:+d}%"
            result_box: dict[str, bytes] = {}

            def _worker() -> None:
                try:
                    data = asyncio.run(
                        asyncio.wait_for(
                            _synthesize_edge_neural_async(speech_text[:600], edge_voice, rate_str),
                            timeout=4.5,
                        )
                    )
                    if data:
                        result_box["audio"] = data
                except Exception:
                    pass

            thread = threading.Thread(target=_worker, daemon=True)
            thread.start()
            thread.join(timeout=4.8)
            audio_bytes = result_box.get("audio", b"")
            if audio_bytes:
                return {
                    "mode": "edge_neural_hindi",
                    "configured": config.sarvam.configured,
                    "gender": clean_gender,
                    "voiceName": edge_voice,
                    "audioBase64": base64.b64encode(audio_bytes).decode("ascii"),
                    "mimeType": "audio/mpeg",
                    "speechText": speech_text,
                }
        except Exception:
            pass

    # 3. Offline fallback
    return {
        "mode": "key_not_set_browser_hindi_fallback",
        "configured": False,
        "gender": clean_gender,
        "voiceName": f"Browser Hindi ({clean_gender})",
        "audioBase64": None,
        "mimeType": None,
        "speechText": speech_text,
        "message": "Offline fallback — using Devanagari Hindi script with browser voice.",
    }
