import React, { useEffect, useMemo, useRef, useState } from 'react';
import { api, encodeWavFromFloat32, formatEventHuman, playBase64Audio, rankHindiVoices } from './api/client.js';
import AmbientBackdrop from './components/AmbientBackdrop.jsx';
import BiometricLoginGate from './components/BiometricLoginGate.jsx';
import { DriftChart, ReplayChart } from './components/Charts.jsx';

const NAV_ITEMS = [
  { id: 'dashboard', label: 'Care Overview', icon: '🏠', subtitle: 'Daily summary, wellbeing trend & recent activity' },
  { id: 'voice', label: 'Voice Companion', icon: '🎙️', subtitle: 'Hinglish phone conversation & safety confirmation' },
  { id: 'medicine', label: 'Medicine Check', icon: '💊', subtitle: 'Pill-strip verification & fixed daily schedule' },
  { id: 'family', label: 'Family & Schedule', icon: '👨‍👩‍👦', subtitle: 'Evening WhatsApp digest, voice trend & best call time' },
  { id: 'privacy', label: 'Privacy & System', icon: '🛡️', subtitle: 'Parent consent controls, guardrails & API docs' },
];

const STRIP_PRESETS = [
  { label: 'Valid Strip (Amlodipine 5 mg)', text: 'Amlodipine Tablets IP 5 mg EXP Mar 2027', blur: 180, glare: 0.02 },
  { label: 'Wrong Strength (10 mg vs 5 mg)', text: 'Amlodipine Tablets IP 10 mg EXP Mar 2027', blur: 170, glare: 0.03 },
  { label: 'Expired Strip', text: 'Metformin 500 mg EXP Jan 2024', blur: 165, glare: 0.04 },
  { label: 'Ambiguous Name', text: 'Amlo 5 mg EXP Dec 2027', blur: 175, glare: 0.03 },
  { label: 'Blurry Photo', text: 'Amlodipine 5 mg', blur: 38, glare: 0.05 },
];

const getQuickUtterances = (parentGender = 'female') => [
  {
    label: 'Feeling lonely today',
    text: parentGender === 'male' ? 'Aaj thoda akela lag raha hai' : 'Aaj thoda akeli lag rahi hoon',
  },
  { label: 'Did not sleep well', text: 'Raat ko neend nahi aayi theek se' },
  {
    label: 'Visited temple & had tea',
    text: parentGender === 'male' ? 'Aaj subah mandir gaye the aur chai pi' : 'Aaj subah mandir gayi thi aur chai pi',
  },
  { label: 'Took my medicine', text: 'Dawai le li hai maine' },
  { label: 'Check medicine strip', text: 'Dawai check karo' },
  { label: 'Keep private ("Ye mat batana")', text: 'Aaj thoda kharch zyada ho gaya, ye mat batana' },
  { label: 'Skip morning calls', text: 'Subah mat bulao' },
  { label: 'Fall / Help alert', text: 'Gir gaya, bachao', danger: true },
];

export default function App() {
  const [theme, setTheme] = useState(() => {
    const saved = localStorage.getItem('akelasaathi_theme');
    if (saved === 'dark' || saved === 'light') return saved;
    return window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  });
  const [activeNav, setActiveNav] = useState('dashboard');
  const [selectedParentId, setSelectedParentId] = useState(() => localStorage.getItem('akelasaathi_parent_id') || 'parent_maa_01');
  const [parentsList, setParentsList] = useState([]);
  const [showAddParent, setShowAddParent] = useState(false);
  const [newParentName, setNewParentName] = useState('');
  const [newParentCity, setNewParentCity] = useState('');
  const [newParentPhone, setNewParentPhone] = useState('');
  const [newParentGender, setNewParentGender] = useState('male');
  const [newParentSalutation, setNewParentSalutation] = useState('Papa');
  const [state, setState] = useState(null);
  const [jobsStatus, setJobsStatus] = useState(null);
  const [authStatus, setAuthStatus] = useState(null);
  const [authToken, setAuthToken] = useState(() => localStorage.getItem('akelasaathi_auth_token') || '');
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState('');
  const [showTechDetails, setShowTechDetails] = useState(false);

  const [activityFilter, setActivityFilter] = useState('all');
  const [callSlot, setCallSlot] = useState('evening');
  const [ttsEnabled, setTtsEnabled] = useState(true);
  const [voiceGender, setVoiceGender] = useState(() => localStorage.getItem('akelasaathi_voice_gender') || 'female');
  const [hindiVoices, setHindiVoices] = useState([]);
  const [activeVoiceLabel, setActiveVoiceLabel] = useState('SwaraNeural (Female)');
  const [utteranceInput, setUtteranceInput] = useState('');
  const [botTyping, setBotTyping] = useState(false);
  const [recordingMic, setRecordingMic] = useState(false);
  const [micLevel, setMicLevel] = useState(0);
  const [chatMessages, setChatMessages] = useState([
    {
      role: 'bot',
      speaker: 'AkelaSaathi',
      text: 'Namaste Maa! Main AkelaSaathi bol raha hoon. Aaj aapka din kaisa raha?',
      tag: 'Ready',
    },
  ]);
  const [activeEsc, setActiveEsc] = useState(null);
  const [escSecondsLeft, setEscSecondsLeft] = useState(8);
  const chatBottomRef = useRef(null);

  const [stripText, setStripText] = useState('');
  const [blurScore, setBlurScore] = useState(180);
  const [glareFraction, setGlareFraction] = useState(0.02);
  const [showManualStripTools, setShowManualStripTools] = useState(false);
  const [uploadedPreview, setUploadedPreview] = useState('');
  const [uploadedImageBase64, setUploadedImageBase64] = useState(null);
  const [extractingOcr, setExtractingOcr] = useState(false);
  const [ocrEngineLabel, setOcrEngineLabel] = useState('');
  const [stripResult, setStripResult] = useState(null);
  const [medName, setMedName] = useState('');
  const [medStrength, setMedStrength] = useState('');
  const [medUnit, setMedUnit] = useState('mg');
  const [medTime, setMedTime] = useState('');
  const [lexiconOptions, setLexiconOptions] = useState([]);

  const [hoveredDriftDay, setHoveredDriftDay] = useState(null);
  const [digestData, setDigestData] = useState(null);
  const [familyReply, setFamilyReply] = useState('call now');
  const [familyReplyStatus, setFamilyReplyStatus] = useState('');
  const [overrideSlot, setOverrideSlot] = useState('');
  const [replayData, setReplayData] = useState(null);
  const [hoveredReplayDay, setHoveredReplayDay] = useState(null);
  const [serviceKeysInfo, setServiceKeysInfo] = useState(null);
  const [keyDraft, setKeyDraft] = useState({
    SARVAM_API_KEY: '',
    GROQ_API_KEY: '',
    GEMINI_API_KEY: '',
    TWILIO_ACCOUNT_SID: '',
    TWILIO_AUTH_TOKEN: '',
    TWILIO_PHONE_NUMBER: '',
    WHATSAPP_TOKEN: '',
    WHATSAPP_PHONE_ID: '',
  });
  const [keySaveMsg, setKeySaveMsg] = useState('');
  const [platformKeys, setPlatformKeys] = useState([]);
  const [newApiKeyName, setNewApiKeyName] = useState('');
  const [createdApiKeySecret, setCreatedApiKeySecret] = useState('');

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
    localStorage.setItem('akelasaathi_theme', theme);
  }, [theme]);

  useEffect(() => {
    localStorage.setItem('akelasaathi_voice_gender', voiceGender);
    setActiveVoiceLabel(voiceGender === 'male' ? 'MadhurNeural (Male)' : 'SwaraNeural (Female)');
  }, [voiceGender]);

  useEffect(() => {
    if (!('speechSynthesis' in window)) return undefined;
    const loadVoices = () => {
      setHindiVoices(rankHindiVoices(window.speechSynthesis.getVoices()));
    };
    loadVoices();
    window.speechSynthesis.onvoiceschanged = loadVoices;
    return () => {
      window.speechSynthesis.onvoiceschanged = null;
    };
  }, []);

  const speakText = async (displayOrFallbackText, devanagariSpeechText = null, genderOverride = voiceGender) => {
    if (!ttsEnabled) return;
    const spokenTarget = devanagariSpeechText || displayOrFallbackText;
    if (!spokenTarget) return;

    // 1. Always try backend Humanoid Neural TTS first (Sarvam Bulbul if key set, else Edge Neural hi-IN-SwaraNeural / MadhurNeural)
    try {
      const ttsRes = await api('/api/voice/tts', {
        method: 'POST',
        body: JSON.stringify({ text: displayOrFallbackText, gender: genderOverride, pace: 0.96 }),
      });
      if (ttsRes.audioBase64) {
        setActiveVoiceLabel(ttsRes.voiceName || (genderOverride === 'male' ? 'MadhurNeural (Male)' : 'SwaraNeural (Female)'));
        await playBase64Audio(ttsRes.audioBase64, ttsRes.mimeType || 'audio/mpeg');
        return;
      }
    } catch {
      // Fall through cleanly if offline
    }

    // 2. Offline browser fallback (Devanagari Hindi script)
    if (!('speechSynthesis' in window)) return;
    try {
      window.speechSynthesis.cancel();
      const utter = new SpeechSynthesisUtterance(spokenTarget);
      const voices = hindiVoices.length ? hindiVoices : rankHindiVoices(window.speechSynthesis.getVoices());
      const preferred =
        voices.find((v) =>
          genderOverride === 'male'
            ? v.name.toLowerCase().includes('madhur') || v.name.toLowerCase().includes('hemant')
            : v.name.toLowerCase().includes('swara') || v.name.toLowerCase().includes('kalpana')
        ) || voices[0];
      if (preferred) {
        utter.voice = preferred;
        utter.lang = preferred.lang;
        setActiveVoiceLabel(preferred.name);
      } else {
        utter.lang = 'hi-IN';
      }
      utter.rate = 0.94;
      utter.pitch = genderOverride === 'male' ? 0.95 : 1.04;
      window.speechSynthesis.speak(utter);
    } catch {
      // Ignore in headless browsers
    }
  };

  const refreshState = async (pidOverride = selectedParentId) => {
    const [next, pRes, jRes, skRes, pkRes] = await Promise.all([
      api(`/api/state?parentId=${encodeURIComponent(pidOverride)}`),
      api('/api/parents'),
      api('/api/jobs/status'),
      api('/api/settings/keys'),
      api('/api/keys'),
    ]);
    setState(next);
    setParentsList(pRes.parents || []);
    setJobsStatus(jRes);
    setServiceKeysInfo(skRes);
    setPlatformKeys(pkRes.keys || []);
    setOverrideSlot(next.banditPlan?.familyOverride || '');
    return next;
  };

  const generateDigest = async (pidOverride = selectedParentId) => {
    const res = await api('/api/digest/generate', { method: 'POST', body: JSON.stringify({ parentId: pidOverride }) });
    setDigestData(res);
  };

  const switchParent = async (nextPid) => {
    localStorage.setItem('akelasaathi_parent_id', nextPid);
    setSelectedParentId(nextPid);
    setStripResult(null);
    setActiveEsc(null);
    const [next] = await Promise.all([refreshState(nextPid), generateDigest(nextPid)]);
    const nextSal = next?.parent?.salutation || (next?.parent?.gender === 'male' ? 'Papa' : 'Maa');
    setChatMessages([
      {
        role: 'bot',
        speaker: 'AkelaSaathi',
        text: `Namaste ${nextSal}! Main AkelaSaathi bol raha hoon. Aaj aapka din kaisa raha?`,
        tag: 'Ready',
      },
    ]);
  };

  const updateParentAddressing = async (nextGender, nextSalutation) => {
    const res = await api(`/api/parents/${encodeURIComponent(selectedParentId)}`, {
      method: 'PATCH',
      body: JSON.stringify({ gender: nextGender, salutation: nextSalutation }),
    });
    const updatedSal = res?.parent?.salutation || nextSalutation;
    await Promise.all([refreshState(selectedParentId), generateDigest(selectedParentId)]);
    setChatMessages((prev) =>
      prev.length === 1 && prev[0].tag === 'Ready'
        ? [
            {
              role: 'bot',
              speaker: 'AkelaSaathi',
              text: `Namaste ${updatedSal}! Main AkelaSaathi bol raha hoon. Aaj aapka din kaisa raha?`,
              tag: 'Ready',
            },
          ]
        : prev
    );
  };

  const refreshAuthStatus = async (tokenOverride = authToken) => {
    const query = tokenOverride ? `?token=${encodeURIComponent(tokenOverride)}` : '';
    const status = await api(`/api/auth/status${query}`);
    setAuthStatus(status);
    if (!status.authenticated && tokenOverride) {
      localStorage.removeItem('akelasaathi_auth_token');
      setAuthToken('');
    }
    return status;
  };

  useEffect(() => {
    (async () => {
      try {
        await Promise.all([refreshAuthStatus(), refreshState(), generateDigest()]);
      } catch (err) {
        setErrorMsg(err.message);
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  useEffect(() => {
    chatBottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [chatMessages, botTyping]);

  useEffect(() => {
    if (!activeEsc || activeEsc.state !== 'CONFIRM_ASKED') return undefined;
    const timer = setInterval(() => {
      setEscSecondsLeft((prev) => (prev > 0 ? prev - 1 : 0));
    }, 1000);
    return () => clearInterval(timer);
  }, [activeEsc]);

  const sendUtterance = async (text, audioBase64 = null) => {
    if (!text.trim()) return;
    setChatMessages((prev) => [...prev, { role: 'parent', speaker: state?.parent?.name || 'Parent', text }]);
    setBotTyping(true);
    try {
      const res = await api('/api/voice/utterance', {
        method: 'POST',
        body: JSON.stringify({ parentId: selectedParentId, utterance: text, slot: callSlot, durationSeconds: 95, audioBase64 }),
      });
      const modeLabel =
        res.sarvamMode === 'sarvam_105b_live'
          ? 'Sarvam-105B Live'
          : res.sarvamMode === 'groq_llama_live'
            ? 'Groq Llama Live'
            : res.sarvamMode === 'gemini_flash_live'
              ? 'Gemini Flash Live'
              : res.intent.replace(/_/g, ' ');
      setChatMessages((prev) => [
        ...prev,
        { role: 'bot', speaker: 'AkelaSaathi', text: res.reply, tag: modeLabel },
      ]);
      speakText(res.reply, res.speechText);
      if (res.escalation) {
        setActiveEsc(res.escalation);
        setEscSecondsLeft(res.escalation.timeoutSeconds || 8);
      }
      if (res.openCamera) setActiveNav('medicine');
      await refreshState();
    } finally {
      setBotTyping(false);
    }
  };

  const handleMicCapture = async () => {
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRec) {
      setErrorMsg('Microphone speech recognition requires Chrome/Edge. You can type Hinglish or click any quick prompt.');
      return;
    }

    setRecordingMic(true);
    let capturedWavB64 = null;
    let stream = null;
    let audioCtx = null;
    const pcmChunks = [];

    try {
      if (navigator.mediaDevices?.getUserMedia) {
        stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        audioCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 16000 });
        const source = audioCtx.createMediaStreamSource(stream);
        const proc = audioCtx.createScriptProcessor(4096, 1, 1);
        proc.onaudioprocess = (e) => {
          const ch = e.inputBuffer.getChannelData(0);
          pcmChunks.push(new Float32Array(ch));
          let sumSq = 0;
          for (let i = 0; i < ch.length; i += 1) sumSq += ch[i] * ch[i];
          const rms = Math.sqrt(sumSq / ch.length);
          setMicLevel(Math.min(100, Math.round(rms * 420)));
        };
        source.connect(proc);
        proc.connect(audioCtx.destination);
      }
    } catch {
      // Fallback to transcript only
    }

    const rec = new SpeechRec();
    rec.lang = 'hi-IN';
    rec.onresult = async (ev) => {
      const transcript = ev.results[0][0].transcript;
      if (pcmChunks.length > 0 && audioCtx) {
        const total = pcmChunks.reduce((acc, c) => acc + c.length, 0);
        const merged = new Float32Array(total);
        let offset = 0;
        for (const chunk of pcmChunks) {
          merged.set(chunk, offset);
          offset += chunk.length;
        }
        capturedWavB64 = encodeWavFromFloat32(merged, audioCtx.sampleRate);
      }
      stream?.getTracks().forEach((t) => t.stop());
      audioCtx?.close().catch(() => {});
      setRecordingMic(false);
      setMicLevel(0);
      await sendUtterance(transcript, capturedWavB64);
    };
    rec.onerror = () => {
      stream?.getTracks().forEach((t) => t.stop());
      audioCtx?.close().catch(() => {});
      setRecordingMic(false);
      setMicLevel(0);
    };
    rec.start();
  };

  const triggerEscalation = async (phrase) => {
    const res = await api('/api/escalation/trigger', {
      method: 'POST',
      body: JSON.stringify({ parentId: selectedParentId, phrase }),
    });
    setChatMessages((prev) => [
      ...prev,
      { role: 'parent', speaker: state?.parent?.name || parentSalutation, text: phrase },
      { role: 'bot', speaker: 'AkelaSaathi · Safety Check', text: res.spokenPrompt, tag: 'Confirmation asked' },
    ]);
    speakText(res.spokenPrompt, res.speechText);
    setActiveEsc(res);
    setEscSecondsLeft(res.timeoutSeconds || 8);
    await refreshState();
  };

  const advanceCurrentEscalation = async (signal) => {
    if (!activeEsc) return;
    const res = await api('/api/escalation/advance', {
      method: 'POST',
      body: JSON.stringify({ escId: activeEsc.escId, signal }),
    });
    setActiveEsc(res);
    speakText(res.spokenPrompt, res.speechText);
    setChatMessages((prev) => [
      ...prev,
      { role: 'bot', speaker: 'AkelaSaathi · Safety Check', text: res.spokenPrompt, tag: res.state },
    ]);
    await refreshState();
  };

  const filteredEvents = useMemo(() => {
    if (!state?.recentEvents) return [];
    if (activityFilter === 'all') return state.recentEvents;
    if (activityFilter === 'medicine') return state.recentEvents.filter((e) => e.type.includes('medicine') || e.type.includes('strip'));
    if (activityFilter === 'calls') return state.recentEvents.filter((e) => e.type.includes('call') || e.type.includes('drift'));
    if (activityFilter === 'private') return state.recentEvents.filter((e) => !e.shareable || e.type === 'hold_back');
    if (activityFilter === 'safety') return state.recentEvents.filter((e) => e.type.includes('distress') || e.type.includes('escalation'));
    return state.recentEvents;
  }, [state, activityFilter]);

  const todayConfirmedIds = useMemo(
    () =>
      new Set(
        state?.recentEvents
          ?.filter((e) => e.type === 'medicine_confirmed' && e.payload?.item_id)
          .map((e) => e.payload.item_id) || []
      ),
    [state]
  );

  const auraMode = useMemo(() => {
    if (activeEsc && activeEsc.state !== 'CANCELLED') return 'alert';
    if (recordingMic || botTyping) return 'voice';
    if (state?.driftReport?.driftFlagged) return 'drift';
    return 'calm';
  }, [activeEsc, recordingMic, botTyping, state]);

  useEffect(() => {
    document.documentElement.setAttribute('data-aura', auraMode);
  }, [auraMode]);

  if (loading) {
    return (
      <div className="content-body">
        <div className="card">Loading AkelaSaathi Care Portal...</div>
      </div>
    );
  }

  if (!state) {
    return (
      <div className="content-body">
        <div className="card">
          <h2>Unable to reach AkelaSaathi service</h2>
          <p className="muted">{errorMsg || 'Please check that the server is running on port 3000.'}</p>
          <button className="btn btn-primary" type="button" onClick={() => window.location.reload()}>Retry</button>
        </div>
      </div>
    );
  }

  const handleAuthenticated = async (session) => {
    localStorage.setItem('akelasaathi_auth_token', session.token);
    setAuthToken(session.token);
    await refreshAuthStatus(session.token);
  };

  const handleLogout = async () => {
    try {
      await api('/api/auth/logout', { method: 'POST', body: JSON.stringify({ token: authToken }) });
    } catch {
      // Ignore network issues
    }
    localStorage.removeItem('akelasaathi_auth_token');
    setAuthToken('');
    await refreshAuthStatus('');
  };

  if (!authStatus?.authenticated) {
    return (
      <>
        <AmbientBackdrop />
        <BiometricLoginGate
          authStatus={authStatus}
          theme={theme}
          onSetTheme={setTheme}
          onAuthenticated={handleAuthenticated}
        />
      </>
    );
  }

  const drift = state.driftReport;
  const plan = state.banditPlan;
  const child = state.family.find((f) => f.role === 'child');
  const parentGender = state.parent?.gender === 'male' ? 'male' : 'female';
  const parentSalutation = state.parent?.salutation || (parentGender === 'male' ? 'Papa' : 'Maa');
  const quickUtterances = getQuickUtterances(parentGender);
  const currentNavMeta = NAV_ITEMS.find((n) => n.id === activeNav) || NAV_ITEMS[0];
  const todayConfirmedCount = todayConfirmedIds.size;
  const allExternalUnset =
    !state.integrations.sarvam.configured &&
    !state.integrations.groq?.configured &&
    !state.integrations.gemini?.configured &&
    !state.integrations.twilio.configured &&
    !state.integrations.whatsapp.configured;

  return (
    <>
      <AmbientBackdrop />
      <div className="app-shell">
        <aside className="sidebar">
          <div>
            <div className="brand-lockup">
              <div className="brand-logo">AS</div>
              <div>
                <div className="brand-name">AkelaSaathi</div>
                <div className="brand-sub">Elder Care &amp; Voice Companion</div>
              </div>
            </div>

            <nav className="nav-list" aria-label="Primary Navigation">
              {NAV_ITEMS.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={`nav-item ${activeNav === item.id ? 'active' : ''}`}
                  onClick={() => setActiveNav(item.id)}
                >
                  <span className="nav-item-left">
                    <span>{item.icon}</span>
                    <span>{item.label}</span>
                  </span>
                  {item.id === 'voice' && activeEsc && activeEsc.state !== 'CANCELLED' && (
                    <span className="badge badge-red">Alert</span>
                  )}
                </button>
              ))}
            </nav>
          </div>

          <div className="sidebar-footer">
            <div className="parent-mini-card">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                <span className="small muted">AI Companion Voice</span>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  style={{ padding: '2px 8px', fontSize: 11.5 }}
                  onClick={() => speakText(`Namaste ${parentSalutation}! Main AkelaSaathi bol raha hoon. Aaj aapka din kaisa raha?`, null, voiceGender)}
                >
                  🔊 Test
                </button>
              </div>
              <div className="theme-switch" role="group" aria-label="AI companion voice" style={{ width: '100%', justifyContent: 'space-between' }}>
                <button
                  type="button"
                  className={`theme-opt ${voiceGender === 'female' ? 'active' : ''}`}
                  style={{ flex: 1 }}
                  onClick={() => setVoiceGender('female')}
                >
                  👩 Female
                </button>
                <button
                  type="button"
                  className={`theme-opt ${voiceGender === 'male' ? 'active' : ''}`}
                  style={{ flex: 1 }}
                  onClick={() => setVoiceGender('male')}
                >
                  👨 Male
                </button>
              </div>
            </div>

            <div className="parent-mini-card">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                <span className="small muted">Active Parent (G9 Isolated)</span>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  style={{ padding: '2px 8px', fontSize: 11.5 }}
                  onClick={() => setShowAddParent((v) => !v)}
                >
                  {showAddParent ? 'Close' : '+ Add'}
                </button>
              </div>
              <select
                value={selectedParentId}
                onChange={(e) => switchParent(e.target.value)}
                aria-label="Select parent profile"
                style={{ padding: '6px 8px', fontSize: 13, marginBottom: 6 }}
              >
                {parentsList.map((p) => (
                  <option key={p.parent_id} value={p.parent_id}>{p.name} ({p.city})</option>
                ))}
              </select>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6, marginBottom: 6 }}>
                <span className="small muted">Call as:</span>
                <div className="theme-switch" role="group" aria-label="Parent addressing">
                  <button
                    type="button"
                    className={`theme-opt ${parentGender === 'female' ? 'active' : ''}`}
                    style={{ padding: '2px 8px', fontSize: 11 }}
                    onClick={() => updateParentAddressing('female', 'Maa')}
                  >
                    👩 Maa
                  </button>
                  <button
                    type="button"
                    className={`theme-opt ${parentGender === 'male' ? 'active' : ''}`}
                    style={{ padding: '2px 8px', fontSize: 11 }}
                    onClick={() => updateParentAddressing('male', 'Papa')}
                  >
                    👨 Papa
                  </button>
                </div>
              </div>
              {showAddParent && (
                <form
                  style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 6, marginBottom: 6 }}
                  onSubmit={async (e) => {
                    e.preventDefault();
                    const res = await api('/api/parents', {
                      method: 'POST',
                      body: JSON.stringify({
                        name: newParentName,
                        city: newParentCity || 'Jaipur',
                        phone: newParentPhone || '+919800001234',
                        gender: newParentGender,
                        salutation: newParentSalutation || (newParentGender === 'male' ? 'Papa' : 'Maa'),
                      }),
                    });
                    setNewParentName('');
                    setNewParentCity('');
                    setNewParentPhone('');
                    setShowAddParent(false);
                    await switchParent(res.parent.parent_id);
                  }}
                >
                  <input type="text" placeholder="Parent name" value={newParentName} onChange={(e) => setNewParentName(e.target.value)} required style={{ padding: '5px 8px', fontSize: 12.5 }} />
                  <div style={{ display: 'flex', gap: 6 }}>
                    <select
                      value={newParentGender}
                      onChange={(e) => {
                        const g = e.target.value;
                        setNewParentGender(g);
                        if (!newParentSalutation || newParentSalutation === 'Maa' || newParentSalutation === 'Papa') {
                          setNewParentSalutation(g === 'male' ? 'Papa' : 'Maa');
                        }
                      }}
                      style={{ padding: '5px 6px', fontSize: 12, flex: 1 }}
                    >
                      <option value="male">Male Elder</option>
                      <option value="female">Female Elder</option>
                    </select>
                    <input
                      type="text"
                      placeholder="Call as (Papa/Maa/Babaji)"
                      value={newParentSalutation}
                      onChange={(e) => setNewParentSalutation(e.target.value)}
                      style={{ padding: '5px 8px', fontSize: 12, flex: 1 }}
                    />
                  </div>
                  <input type="text" placeholder="City (e.g. Pune)" value={newParentCity} onChange={(e) => setNewParentCity(e.target.value)} style={{ padding: '5px 8px', fontSize: 12.5 }} />
                  <input type="text" placeholder="Phone (+91...)" value={newParentPhone} onChange={(e) => setNewParentPhone(e.target.value)} style={{ padding: '5px 8px', fontSize: 12.5 }} />
                  <button type="submit" className="btn btn-primary btn-sm">Create Parent</button>
                </form>
              )}
              <div className="parent-mini-meta">
                Signed in: {authStatus.session?.displayName || child?.name || 'Rohan'} ({authStatus.session?.method?.replace(/_/g, ' ')})
              </div>
              <div style={{ marginTop: 8 }}>
                <span
                  className={`badge ${allExternalUnset ? 'badge-amber' : 'badge-green'}`}
                  style={{ width: '100%', justifyContent: 'center' }}
                  title="Configure optional Sarvam, Twilio, and WhatsApp keys in Privacy & System."
                >
                  {allExternalUnset ? 'Local Mode · Keys not set' : 'External APIs Connected'}
                </span>
              </div>
            </div>
          </div>
        </aside>

        <div className="main-area">
          <header className="top-header">
            <div className="page-title-wrap">
              <h1>{currentNavMeta.label}</h1>
              <p>{currentNavMeta.subtitle}</p>
            </div>
            <div className="header-controls">
              <a className="btn btn-secondary btn-sm" href="/api/docs" target="_blank" rel="noreferrer">
                API Explorer
              </a>
              <button
                className="btn btn-secondary btn-sm"
                type="button"
                onClick={async () => {
                  const next = await api('/api/demo/reset', { method: 'POST' });
                  localStorage.setItem('akelasaathi_parent_id', 'parent_maa_01');
                  setSelectedParentId('parent_maa_01');
                  setState(next);
                  setActiveEsc(null);
                  setStripResult(null);
                  await Promise.all([refreshState('parent_maa_01'), generateDigest('parent_maa_01')]);
                }}
              >
                Reset Demo
              </button>
              <div className="header-divider" aria-hidden="true" />
              <div className="theme-switch" role="group" aria-label="Color theme">
                <button
                  type="button"
                  className={`theme-opt ${theme === 'light' ? 'active' : ''}`}
                  onClick={() => setTheme('light')}
                >
                  ☀️ Light
                </button>
                <button
                  type="button"
                  className={`theme-opt ${theme === 'dark' ? 'active' : ''}`}
                  onClick={() => setTheme('dark')}
                >
                  🌙 Dark
                </button>
              </div>
              <button className="btn btn-secondary btn-sm" type="button" onClick={handleLogout}>
                🔒 Sign Out
              </button>
            </div>
          </header>

          <div className="content-body">
            {errorMsg && (
              <div className="alert-box" style={{ marginBottom: 18, marginTop: 0, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span>{errorMsg}</span>
                <button className="btn btn-secondary btn-sm" type="button" onClick={() => setErrorMsg('')}>Dismiss</button>
              </div>
            )}

            {activeNav === 'dashboard' && (
              <>
                <div className="kpi-grid">
                  <div className="kpi-card">
                    <div className="kpi-label">
                      <span>Voice Wellbeing</span>
                      <span className={`badge ${drift.driftFlagged ? 'badge-amber' : 'badge-green'}`}>
                        {drift.driftFlagged ? 'Gentle Shift' : 'Steady'}
                      </span>
                    </div>
                    <div className="kpi-value">{drift.driftFlagged ? 'Quieter Week' : 'Normal'}</div>
                    <div className="kpi-sub">Based on {drift.baselineCalls}-call personal baseline</div>
                  </div>

                  <div className="kpi-card">
                    <div className="kpi-label">
                      <span>Medicines Today</span>
                      <span className="badge badge-primary">Fixed Schedule</span>
                    </div>
                    <div className="kpi-value">{todayConfirmedCount} / {state.medicineSchedule.length}</div>
                    <div className="kpi-sub">Confirmed by voice or strip scan</div>
                  </div>

                  <div className="kpi-card">
                    <div className="kpi-label">
                      <span>Next Social Call</span>
                      <span className="badge badge-blue">Smart Timing</span>
                    </div>
                    <div className="kpi-value" style={{ fontSize: 19 }}>{plan.chosenLabel}</div>
                    <div className="kpi-sub">Learned best time for {parentSalutation} to pick up</div>
                  </div>

                  <div className="kpi-card">
                    <div className="kpi-label">
                      <span>Safety Monitor</span>
                      <span className={`badge ${activeEsc && activeEsc.state.startsWith('ESCALATE') ? 'badge-red' : 'badge-green'}`}>
                        {activeEsc?.state || 'Ready'}
                      </span>
                    </div>
                    <div className="kpi-value">{state.recentEscalations.length ? state.recentEscalations[0].state : 'Calm'}</div>
                    <div className="kpi-sub">Distress confirmation &amp; 112 guidance</div>
                  </div>
                </div>

                <div className="grid-asymmetric">
                  <section className="card">
                    <div className="card-title-row">
                      <h2>Recent Care Timeline</h2>
                      <div className="chip-bar" style={{ marginTop: 0 }}>
                        {[
                          ['all', 'All'],
                          ['medicine', 'Medicines'],
                          ['calls', 'Calls'],
                          ['private', 'Private'],
                          ['safety', 'Safety'],
                        ].map(([id, label]) => (
                          <button
                            key={id}
                            type="button"
                            className={`chip-btn ${activityFilter === id ? 'active' : ''}`}
                            onClick={() => setActivityFilter(id)}
                          >
                            {label}
                          </button>
                        ))}
                      </div>
                    </div>
                    <div className="activity-list">
                      {filteredEvents.slice(0, 8).map((evt) => {
                        const item = formatEventHuman(evt, parentSalutation);
                        return (
                          <div key={evt.event_id} className="activity-item">
                            <div className="activity-icon">{item.icon}</div>
                            <div className="activity-body">
                              <div className="activity-title">{item.title}</div>
                              <div className="activity-desc">{item.desc}</div>
                            </div>
                            {!evt.shareable && <span className="badge badge-amber">Private</span>}
                          </div>
                        );
                      })}
                    </div>
                  </section>

                  <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
                    <section className="card">
                      <div className="card-title-row">
                        <h2>Wellbeing Insight</h2>
                        <span className="badge badge-primary">Non-Clinical</span>
                      </div>
                      <p style={{ margin: 0, fontWeight: 500 }}>{drift.trendCard.headline}</p>
                      <div className="opener-callout">
                        <div className="opener-callout-label">Suggested Conversation Opener</div>
                        <div className="opener-callout-text">"{drift.trendCard.opener}"</div>
                      </div>
                      <div className="composer-row">
                        <button className="btn btn-primary btn-sm" type="button" onClick={() => setActiveNav('voice')}>
                          Open Voice Call Simulator
                        </button>
                        <button className="btn btn-secondary btn-sm" type="button" onClick={() => setActiveNav('family')}>
                          View Weekly Chart
                        </button>
                      </div>
                    </section>

                    <section className="card">
                      <div className="card-title-row">
                        <h2>Today's Medicine Schedule</h2>
                        <button className="btn btn-secondary btn-sm" type="button" onClick={() => setActiveNav('medicine')}>
                          Verify Strip
                        </button>
                      </div>
                      <div className="activity-list">
                        {state.medicineSchedule.map((m) => {
                          const taken = todayConfirmedIds.has(m.item_id);
                          return (
                            <div key={m.item_id} className="slot-row" style={{ marginBottom: 0 }}>
                              <div>
                                <div style={{ fontWeight: 600, fontSize: 14 }}>{m.drug_name} {m.strength_value} {m.strength_unit}</div>
                                <div className="small muted">{m.time_of_day}</div>
                              </div>
                              <span className={`badge ${taken ? 'badge-green' : 'badge-amber'}`}>
                                {taken ? 'Taken ✓' : 'Scheduled'}
                              </span>
                            </div>
                          );
                        })}
                      </div>
                    </section>
                  </div>
                </div>
              </>
            )}

            {activeNav === 'voice' && (
              <div className="grid-asymmetric">
                <section className="card">
                  <div className="card-title-row">
                    <h2>Hinglish Companion Call</h2>
                    <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                      <select value={callSlot} onChange={(e) => setCallSlot(e.target.value)} style={{ width: 'auto', padding: '6px 10px' }}>
                        <option value="morning">Morning Call</option>
                        <option value="afternoon">Afternoon Call</option>
                        <option value="evening">Evening Call</option>
                        <option value="late_evening">Late Evening</option>
                      </select>
                      <button
                        type="button"
                        className={`btn btn-sm ${recordingMic ? 'btn-danger' : 'btn-secondary'}`}
                        onClick={handleMicCapture}
                      >
                        {recordingMic ? 'Listening...' : '🎤 Speak'}
                      </button>
                    </div>
                  </div>

                  <div className="chat-window" aria-live="polite">
                    {chatMessages.map((msg, idx) => (
                      <div key={idx} className={`bubble ${msg.role === 'parent' ? 'bubble-parent' : 'bubble-bot'}`}>
                        <div className="bubble-meta">{msg.speaker}{msg.tag ? ` · ${msg.tag}` : ''}</div>
                        <div>{msg.text}</div>
                      </div>
                    ))}
                    {botTyping && (
                      <div className="bubble bubble-bot">
                        <div className="bubble-meta">AkelaSaathi</div>
                        <div className="muted">Typing Hinglish reply...</div>
                      </div>
                    )}
                    <div ref={chatBottomRef} />
                  </div>

                  {recordingMic && (
                    <div style={{ marginBottom: 10 }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12 }}>
                        <span>Live Microphone Input Level</span>
                        <span>{micLevel}%</span>
                      </div>
                      <div className="meter-track">
                        <div className="meter-fill" style={{ width: `${Math.max(8, micLevel)}%` }} />
                      </div>
                    </div>
                  )}

                  <form
                    className="composer-row"
                    onSubmit={async (e) => {
                      e.preventDefault();
                      const txt = utteranceInput;
                      setUtteranceInput('');
                      await sendUtterance(txt);
                    }}
                  >
                    <input
                      type="text"
                      value={utteranceInput}
                      onChange={(e) => setUtteranceInput(e.target.value)}
                      placeholder="Speak or type in Hinglish (e.g., 'Aaj mandir gayi thi', 'Raat ko neend nahi aayi')..."
                      required
                    />
                    <button className="btn btn-primary" type="submit" disabled={botTyping}>Send</button>
                  </form>

                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 12, gap: 10, flexWrap: 'wrap' }}>
                    <label className="small muted" style={{ display: 'inline-flex', alignItems: 'center', gap: 6, cursor: 'pointer' }}>
                      <input type="checkbox" checked={ttsEnabled} onChange={(e) => setTtsEnabled(e.target.checked)} style={{ width: 'auto' }} />
                      Speak Hindi replies aloud
                    </label>
                    <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                      <div className="theme-switch" role="group" aria-label="Voice gender">
                        <button
                          type="button"
                          className={`theme-opt ${voiceGender === 'female' ? 'active' : ''}`}
                          onClick={() => setVoiceGender('female')}
                        >
                          👩 Female
                        </button>
                        <button
                          type="button"
                          className={`theme-opt ${voiceGender === 'male' ? 'active' : ''}`}
                          onClick={() => setVoiceGender('male')}
                        >
                          👨 Male
                        </button>
                      </div>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={() => speakText(`Namaste ${parentSalutation}! Main AkelaSaathi bol raha hoon. Aaj aapka din kaisa raha?`, null, voiceGender)}
                      >
                        🔊 Test Voice
                      </button>
                      <span className="badge badge-primary" style={{ fontSize: 11 }}>
                        {activeVoiceLabel}
                      </span>
                    </div>
                  </div>
                  <div className="small muted mt-sm">
                    {state.integrations.sarvam.configured
                      ? 'Human voice powered by Sarvam Bulbul Neural TTS.'
                      : 'Human neural Hindi voice active (Female: hi-IN-SwaraNeural · Male: hi-IN-MadhurNeural).'}
                  </div>

                  <div className="chip-bar">
                    {quickUtterances.map((q) => (
                      <button
                        key={q.label}
                        type="button"
                        className={`chip-btn ${q.danger ? 'chip-btn-danger' : ''}`}
                        onClick={() => sendUtterance(q.text)}
                      >
                        {q.label}
                      </button>
                    ))}
                  </div>
                </section>

                <section className="card">
                  <div className="card-title-row">
                    <h2>Distress Safety Check</h2>
                    <span className={`badge ${activeEsc?.state?.startsWith('ESCALATE') ? 'badge-red' : 'badge-green'}`}>
                      {activeEsc?.state || 'Listening on Call'}
                    </span>
                  </div>
                  <p className="small muted">
                    If {parentSalutation} says a distress phrase like "gir gaya" or "seene mein dard", AkelaSaathi asks for a quick "Haan / Na" confirmation before alerting family and advising 112.
                  </p>

                  <div className="chip-bar">
                    <button className="btn btn-danger btn-sm" type="button" onClick={() => triggerEscalation('gir gaya')}>Simulate "Gir gaya"</button>
                    <button className="btn btn-danger btn-sm" type="button" onClick={() => triggerEscalation('seene mein dard')}>Simulate "Chest pain"</button>
                    <button className="btn btn-secondary btn-sm" type="button" onClick={() => triggerEscalation('saans nahi aa rahi')}>Simulate "Breathless"</button>
                  </div>

                  {activeEsc && (
                    <div className="alert-box">
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                        <strong>{activeEsc.spokenPrompt}</strong>
                        {activeEsc.state === 'CONFIRM_ASKED' && <span className="badge badge-amber">{escSecondsLeft}s</span>}
                      </div>
                      {activeEsc.state === 'CONFIRM_ASKED' && (
                        <div className="meter-track">
                          <div className="meter-fill meter-fill-danger" style={{ width: `${(escSecondsLeft / 8) * 100}%` }} />
                        </div>
                      )}
                      <div className="chip-bar">
                        <button className="btn btn-primary btn-sm" type="button" onClick={() => advanceCurrentEscalation('haan')}>{parentSalutation} says "Haan" (Safe)</button>
                        <button className="btn btn-danger btn-sm" type="button" onClick={() => advanceCurrentEscalation('na')}>{parentSalutation} says "Na"</button>
                        <button className="btn btn-danger btn-sm" type="button" onClick={() => advanceCurrentEscalation('timeout')}>No Reply (8s)</button>
                        <button className="btn btn-secondary btn-sm" type="button" onClick={() => advanceCurrentEscalation('child_unanswered')}>Escalate to Backup</button>
                      </div>
                    </div>
                  )}

                  <h3 style={{ fontSize: 14, marginTop: 18, marginBottom: 10 }}>Recent Safety Checks</h3>
                  <div className="activity-list">
                    {state.recentEscalations.length ? (
                      state.recentEscalations.map((esc) => (
                        <div key={esc.esc_id} className="slot-row" style={{ marginBottom: 0 }}>
                          <div>
                            <div style={{ fontWeight: 600, fontSize: 13.5 }}>Phrase: "{esc.trigger_keyword}"</div>
                            <div className="small muted">{esc.outcome.replace(/_/g, ' ')}</div>
                          </div>
                          <span className={`badge ${esc.state === 'CANCELLED' ? 'badge-green' : 'badge-red'}`}>{esc.state}</span>
                        </div>
                      ))
                    ) : (
                      <p className="small muted">No safety alerts triggered.</p>
                    )}
                  </div>
                </section>
              </div>
            )}

            {activeNav === 'medicine' && (
              <div className="grid-2">
                <section className="card">
                  <div className="card-title-row">
                    <h2>Verify Medicine Strip</h2>
                    <span className="badge badge-primary">Exact Strength Check</span>
                  </div>
                  <p className="small muted">
                    Upload a photo of any medicine strip — AkelaSaathi extracts the printed name, strength &amp; expiry automatically, checks sharpness &amp; glare, and compares against {parentSalutation}&apos;s schedule.
                  </p>

                  <form
                    onSubmit={async (e) => {
                      e.preventDefault();
                      if (!stripText.trim() && !uploadedImageBase64) {
                        setErrorMsg('Please upload a medicine strip photo (or expand Test Presets / Manual Override).');
                        return;
                      }
                      const res = await api('/api/strip/verify', {
                        method: 'POST',
                        body: JSON.stringify({
                          parentId: selectedParentId,
                          ocrText: stripText,
                          blurScore: Number(blurScore || 160),
                          glareFraction: Number(glareFraction || 0),
                          imageBase64: uploadedImageBase64,
                        }),
                      });
                      if (res.extractedText && !stripText.trim()) {
                        setStripText(res.extractedText);
                      }
                      if (res.imageQuality) {
                        setBlurScore(res.imageQuality.blurScore);
                        setGlareFraction(res.imageQuality.glareFraction);
                      }
                      setStripResult(res);
                      speakText(res.spokenMessage, res.speechText);
                      await refreshState();
                    }}
                  >
                    <label className="dropzone" style={{ display: 'block', marginBottom: 14 }}>
                      <div style={{ fontWeight: 600, fontSize: 14 }}>
                        {extractingOcr ? '🔍 Extracting label & verifying strip...' : '📷 Upload or Snap Medicine Strip Photo'}
                      </div>
                      <div className="small muted">Automatically reads printed drug name, mg strength, expiry, sharpness &amp; glare</div>
                      <input
                        type="file"
                        accept="image/*"
                        style={{ display: 'none' }}
                        onChange={(e) => {
                          const file = e.target.files?.[0];
                          if (!file) return;
                          e.target.value = '';
                          const reader = new FileReader();
                          reader.onload = async () => {
                            const b64 = reader.result;
                            setUploadedImageBase64(b64);
                            setUploadedPreview(b64);
                            setStripText('');
                            setExtractingOcr(true);
                            setOcrEngineLabel('');
                            try {
                              const ocrRes = await api('/api/strip/ocr', {
                                method: 'POST',
                                body: JSON.stringify({ imageBase64: b64 }),
                              });
                              const qBlur = ocrRes.imageQuality?.blurScore ?? 180;
                              const qGlare = ocrRes.imageQuality?.glareFraction ?? 0.02;
                              setBlurScore(qBlur);
                              setGlareFraction(qGlare);
                              const extText = ocrRes.extractedText || '';
                              setStripText(extText);
                              setOcrEngineLabel(
                                ocrRes.engine === 'gemini_vision_ocr'
                                  ? 'Gemini Vision OCR'
                                  : 'RapidOCR Offline'
                              );
                              const verRes = await api('/api/strip/verify', {
                                method: 'POST',
                                body: JSON.stringify({
                                  parentId: selectedParentId,
                                  ocrText: extText,
                                  blurScore: Number(qBlur),
                                  glareFraction: Number(qGlare),
                                  imageBase64: b64,
                                }),
                              });
                              if (verRes.extractedText && !extText) {
                                setStripText(verRes.extractedText);
                              }
                              setStripResult(verRes);
                              speakText(verRes.spokenMessage, verRes.speechText);
                              await refreshState();
                            } catch (err) {
                              setErrorMsg(err.message);
                            } finally {
                              setExtractingOcr(false);
                            }
                          };
                          reader.readAsDataURL(file);
                        }}
                      />
                      {uploadedPreview && <img className="strip-img" src={uploadedPreview} alt="Medicine strip preview" />}
                    </label>

                    {(uploadedPreview || stripText) && (
                      <div className="slot-row" style={{ display: 'block', marginBottom: 14 }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                          <span style={{ fontWeight: 600, fontSize: 13 }}>Auto-Extracted Label Details</span>
                          <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                            {ocrEngineLabel && <span className="badge badge-green" style={{ fontSize: 11 }}>{ocrEngineLabel}</span>}
                            {uploadedPreview && (
                              <button
                                type="button"
                                className="btn btn-secondary btn-sm"
                                style={{ padding: '2px 8px', fontSize: 11.5 }}
                                onClick={() => {
                                  setUploadedImageBase64(null);
                                  setUploadedPreview('');
                                  setOcrEngineLabel('');
                                  setStripText('');
                                }}
                              >
                                Clear
                              </button>
                            )}
                          </div>
                        </div>
                        <div className="small" style={{ wordBreak: 'break-word' }}>
                          {extractingOcr ? 'Reading text from strip image...' : (stripText || 'No legible printed text found yet.')}
                        </div>
                        <div className="small muted" style={{ marginTop: 4 }}>
                          Sharpness: <strong>{blurScore || 0}</strong> · Glare: <strong>{Math.round((Number(glareFraction) || 0) * 100)}%</strong>
                        </div>
                      </div>
                    )}

                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={() => setShowManualStripTools((v) => !v)}
                      >
                        {showManualStripTools ? 'Hide Test Presets & Manual Edit' : '🛠️ Test Presets / Manual Edit'}
                      </button>
                    </div>

                    {showManualStripTools && (
                      <div style={{ marginBottom: 14, paddingTop: 6, borderTop: '1px solid var(--border)' }}>
                        <div className="chip-bar" style={{ marginBottom: 12 }}>
                          {STRIP_PRESETS.map((p) => (
                            <button
                              key={p.label}
                              type="button"
                              className={`chip-btn ${stripText === p.text ? 'active' : ''}`}
                              onClick={() => {
                                setUploadedImageBase64(null);
                                setUploadedPreview('');
                                setOcrEngineLabel('Demo Preset');
                                setStripText(p.text);
                                setBlurScore(p.blur);
                                setGlareFraction(p.glare);
                              }}
                            >
                              {p.label}
                            </button>
                          ))}
                        </div>
                        <div style={{ marginBottom: 10 }}>
                          <label className="field-label">Manual Override Text</label>
                          <textarea
                            rows={2}
                            value={stripText}
                            onChange={(e) => setStripText(e.target.value)}
                            placeholder="Optional: edit extracted text or type label text..."
                          />
                        </div>
                        <div className="grid-2" style={{ gap: 12 }}>
                          <div>
                            <label className="field-label">Image Sharpness ({blurScore || 0})</label>
                            <input type="number" value={blurScore} onChange={(e) => setBlurScore(e.target.value)} min="0" max="10000" step="0.1" />
                          </div>
                          <div>
                            <label className="field-label">Glare Level ({Math.round((Number(glareFraction) || 0) * 100)}%)</label>
                            <input type="number" step="0.001" value={glareFraction} onChange={(e) => setGlareFraction(e.target.value)} min="0" max="1" />
                          </div>
                        </div>
                      </div>
                    )}

                    <button className="btn btn-primary" type="submit" style={{ width: '100%' }} disabled={extractingOcr}>
                      {extractingOcr ? 'Reading Strip Photo...' : (uploadedImageBase64 ? 'Re-Verify Photo & Speak Result' : 'Check Strip & Speak Result')}
                    </button>
                  </form>
                </section>

                <section className="card">
                  <div className="card-title-row">
                    <h2>Verification Result &amp; Schedule</h2>
                    <span className="badge">No AI Guessing</span>
                  </div>

                  {stripResult ? (
                    <div className="opener-callout" style={{ marginTop: 0, background: stripResult.status === 'verified_match' ? 'var(--green-soft)' : 'var(--red-soft)', borderColor: 'transparent' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                        <span className={`badge ${stripResult.status === 'verified_match' ? 'badge-green' : 'badge-red'}`}>
                          {stripResult.status.replace(/_/g, ' ').toUpperCase()}
                        </span>
                        {stripResult.offerFamilyCall && <span className="badge badge-red">Offer Family Call</span>}
                      </div>
                      <div style={{ fontWeight: 600, fontSize: 15 }}>"{stripResult.spokenMessage}"</div>
                      {stripResult.parsed && (
                        <div className="small muted" style={{ marginTop: 8 }}>
                          Detected: <strong>{stripResult.parsed.canonicalName || stripResult.parsed.drugName}</strong> ·{' '}
                          Strength: <strong>{stripResult.parsed.printedStrength}</strong> ·{' '}
                          Expiry: <strong>{stripResult.parsed.expiryRaw}</strong>
                        </div>
                      )}
                    </div>
                  ) : (
                    <div className="slot-row">
                      <span className="small muted">Choose a test strip or upload a photo on the left to hear {parentSalutation}&apos;s verification readout.</span>
                    </div>
                  )}

                  <h3 style={{ fontSize: 14, marginTop: 18, marginBottom: 10 }}>{parentSalutation}&apos;s Fixed Daily Schedule</h3>
                  <div className="activity-list">
                    {state.medicineSchedule.map((m) => (
                      <div key={m.item_id} className="slot-row" style={{ marginBottom: 0 }}>
                        <div>
                          <div style={{ fontWeight: 600 }}>{m.drug_name} {m.strength_value} {m.strength_unit}</div>
                          <div className="small muted">{m.time_of_day}</div>
                        </div>
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          onClick={async () => {
                            await api(`/api/family/${selectedParentId}/schedule/${m.item_id}`, { method: 'DELETE' });
                            await refreshState();
                          }}
                        >
                          Remove
                        </button>
                      </div>
                    ))}
                  </div>

                  <form
                    className="mt-md"
                    onSubmit={async (e) => {
                      e.preventDefault();
                      await api(`/api/family/${selectedParentId}/schedule`, {
                        method: 'POST',
                        body: JSON.stringify({
                          drugName: medName,
                          strengthValue: Number(medStrength),
                          strengthUnit: medUnit,
                          timeOfDay: medTime,
                        }),
                      });
                      setMedName('');
                      setMedStrength('');
                      setMedTime('');
                      setLexiconOptions([]);
                      await refreshState();
                    }}
                  >
                    <label className="field-label">Add New Medicine</label>
                    <div className="grid-2" style={{ gap: 8, marginBottom: 8 }}>
                      <div className="autocomplete-wrap">
                        <input
                          type="text"
                          placeholder="Medicine name (e.g. Telmisartan)"
                          value={medName}
                          onChange={async (e) => {
                            const val = e.target.value;
                            setMedName(val);
                            if (val.trim().length < 2) {
                              setLexiconOptions([]);
                              return;
                            }
                            const { items } = await api(`/api/lexicon/search?q=${encodeURIComponent(val.trim())}`);
                            setLexiconOptions(items);
                          }}
                          required
                        />
                        {lexiconOptions.length > 0 && (
                          <div className="autocomplete-list">
                            {lexiconOptions.map((item) => (
                              <div
                                key={item.drug_id}
                                className="autocomplete-opt"
                                onClick={() => {
                                  setMedName(item.composition_1);
                                  setLexiconOptions([]);
                                }}
                              >
                                {item.brand_name} ({item.composition_1})
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                      <div style={{ display: 'flex', gap: 6 }}>
                        <input type="number" step="0.1" placeholder="Dose" value={medStrength} onChange={(e) => setMedStrength(e.target.value)} required />
                        <select value={medUnit} onChange={(e) => setMedUnit(e.target.value)} style={{ width: 90 }}>
                          <option value="mg">mg</option>
                          <option value="mcg">mcg</option>
                          <option value="g">g</option>
                          <option value="ml">ml</option>
                        </select>
                      </div>
                    </div>
                    <div className="composer-row">
                      <input type="text" placeholder="Fixed Time (e.g. 07:30 AM)" value={medTime} onChange={(e) => setMedTime(e.target.value)} required />
                      <button className="btn btn-primary" type="submit">Add</button>
                    </div>
                  </form>
                </section>
              </div>
            )}

            {activeNav === 'family' && (
              <>
                <div className="grid-2">
                  <section className="card">
                    <div className="card-title-row">
                      <h2>Evening WhatsApp Summary</h2>
                      <span className={`badge ${state.integrations.whatsapp.configured ? 'badge-green' : 'badge-amber'}`}>
                        {state.integrations.whatsapp.configured ? 'WhatsApp Live' : 'Preview Mode (Key not set)'}
                      </span>
                    </div>
                    <p className="small muted">Generated strictly from daily care events — never shares private items or transcripts.</p>

                    {digestData && <div className="wa-card">{digestData.text}</div>}

                    <div className="composer-row mt-md">
                      <button type="button" className="btn btn-primary btn-sm" onClick={() => generateDigest()}>Refresh Summary</button>
                      <input
                        type="text"
                        value={familyReply}
                        onChange={(e) => setFamilyReply(e.target.value)}
                        placeholder="Reply: 'call now' or 'stop'"
                        style={{ flex: 1 }}
                      />
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={async () => {
                          const res = await api('/api/webhooks/whatsapp', {
                            method: 'POST',
                            body: JSON.stringify({ parentId: selectedParentId, reply: familyReply }),
                          });
                          setFamilyReplyStatus(res.actionMessage);
                          await refreshState();
                        }}
                      >
                        Send Reply
                      </button>
                    </div>
                    {familyReplyStatus && <p className="small muted mt-sm">{familyReplyStatus}</p>}
                  </section>

                  <section className="card">
                    <div className="card-title-row">
                      <h2>Weekly Voice Wellbeing Trend</h2>
                      <span className={`badge ${drift.driftFlagged ? 'badge-amber' : 'badge-green'}`}>
                        {drift.driftFlagged ? 'Gentle Shift' : 'Steady'}
                      </span>
                    </div>
                    <p style={{ margin: '0 0 8px', fontWeight: 500 }}>{drift.trendCard.headline}</p>
                    <DriftChart history={drift.history} onHover={setHoveredDriftDay} />
                    {hoveredDriftDay && (
                      <div className="small muted mt-sm">
                        <strong>{hoveredDriftDay.date}</strong> · Pitch/Tone Shift: {hoveredDriftDay.groups?.prosody?.cusum ?? 0} · Pacing Shift: {hoveredDriftDay.groups?.timing?.cusum ?? 0}
                      </div>
                    )}
                    <div className="chip-bar">
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={async () => {
                          await api('/api/drift/simulate-call', {
                            method: 'POST',
                            body: JSON.stringify({ parentId: selectedParentId, affectMode: 'calm', durationSeconds: 130, voicedSeconds: 80, transcript: 'Aaj mandir gayi thi, bahut accha laga' }),
                          });
                          await refreshState();
                        }}
                      >
                        + Log Cheerful Call
                      </button>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={async () => {
                          await api('/api/drift/simulate-call', {
                            method: 'POST',
                            body: JSON.stringify({ parentId: selectedParentId, affectMode: 'quiet', durationSeconds: 70, voicedSeconds: 45, transcript: 'Haan theek hai, kuch nahi' }),
                          });
                          await refreshState();
                        }}
                      >
                        + Log Quieter Call
                      </button>
                    </div>
                  </section>
                </div>

                <div className="grid-2 mt-lg">
                  <section className="card">
                    <div className="card-title-row">
                      <h2>Preferred Social Call Timing</h2>
                      <span className="badge badge-blue">Smart Scheduler</span>
                    </div>
                    {plan.arms.map((a) => (
                      <div key={a.arm} className="slot-row">
                        <div style={{ flex: 1 }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                            <strong style={{ fontSize: 14 }}>{a.label}</strong>
                            {a.arm === plan.chosenSlot && <span className="badge badge-green">Best Time</span>}
                            {a.blocked && <span className="badge badge-red">Blocked</span>}
                          </div>
                          <div className="small muted">{a.n} calls logged · Answer likelihood score {a.ucb}</div>
                        </div>
                        <div style={{ display: 'flex', gap: 6 }}>
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            onClick={async () => {
                              await api(`/api/family/${selectedParentId}/best-time`, {
                                method: 'PUT',
                                body: JSON.stringify(a.blocked ? { unblockSlot: a.arm } : { blockSlot: a.arm, reason: 'family' }),
                              });
                              await refreshState();
                            }}
                          >
                            {a.blocked ? 'Allow' : 'Block'}
                          </button>
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            onClick={async () => {
                              await api(`/api/family/${selectedParentId}/best-time`, {
                                method: 'PUT',
                                body: JSON.stringify({ logRewardSlot: a.arm, reward: 1.0 }),
                              });
                              await refreshState();
                            }}
                          >
                            Answered
                          </button>
                        </div>
                      </div>
                    ))}

                    <div className="composer-row mt-md">
                      <select value={overrideSlot} onChange={(e) => setOverrideSlot(e.target.value)} style={{ flex: 1 }}>
                        <option value="">Automatic (Adaptive Best Time)</option>
                        <option value="morning">Always Morning (10:00 AM)</option>
                        <option value="afternoon">Always Afternoon (03:00 PM)</option>
                        <option value="evening">Always Evening (06:00 PM)</option>
                        <option value="late_evening">Always Late Evening (08:30 PM)</option>
                      </select>
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        onClick={async () => {
                          await api(`/api/family/${selectedParentId}/best-time`, {
                            method: 'PUT',
                            body: JSON.stringify({ overrideSlot: overrideSlot || null }),
                          });
                          await refreshState();
                        }}
                      >
                        Save Preference
                      </button>
                    </div>
                  </section>

                  <section className="card">
                    <div className="card-title-row">
                      <h2>Call Timing Simulation (50 Families)</h2>
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        onClick={async () => {
                          const sim = await api('/api/scheduler/replay', {
                            method: 'POST',
                            body: JSON.stringify({ numParents: 50, days: 30 }),
                          });
                          setReplayData(sim);
                        }}
                      >
                        Run 30-Day Test
                      </button>
                    </div>
                    <p className="small muted">Compares adaptive call scheduling against a fixed 6 PM call across 50 simulated families.</p>

                    {replayData ? (
                      <>
                        <div className="grid-2" style={{ gap: 10, marginBottom: 12 }}>
                          <div className="slot-row" style={{ marginBottom: 0 }}>
                            <span className="small">Adaptive Answer Score</span>
                            <strong>{replayData.linucbMeanReward}</strong>
                          </div>
                          <div className="slot-row" style={{ marginBottom: 0 }}>
                            <span className="small">Improvement vs Fixed 6 PM</span>
                            <span className="badge badge-green">+{replayData.improvementVsFixedPct}%</span>
                          </div>
                        </div>
                        <ReplayChart curve={replayData.curve} onHover={setHoveredReplayDay} />
                        {hoveredReplayDay && (
                          <div className="small muted mt-sm">
                            Day {hoveredReplayDay.day}: Adaptive {hoveredReplayDay.linucbAvgReward} vs Fixed 6 PM {hoveredReplayDay.fixedAvgReward}
                          </div>
                        )}
                      </>
                    ) : (
                      <div className="slot-row">
                        <span className="small muted">Click "Run 30-Day Test" to visualize answer-rate improvement.</span>
                      </div>
                    )}
                  </section>
                </div>
              </>
            )}

            {activeNav === 'privacy' && (
              <>
              <div className="grid-2">
                <section className="card">
                  <div className="card-title-row">
                    <h2>Parent Consent &amp; Privacy Controls</h2>
                    <span className="badge badge-green">Parent Controlled</span>
                  </div>
                  {Object.entries(state.consents).map(([scope, info]) => (
                    <div key={scope} className="switch-row">
                      <div>
                        <div style={{ fontWeight: 600, fontSize: 14 }}>
                          {scope === 'call_features'
                            ? 'Voice Pattern Wellbeing Baseline'
                            : scope === 'digest'
                              ? 'Daily Family WhatsApp Summary'
                              : 'Emergency Keyword Listening on Calls'}
                        </div>
                        <div className="small muted">
                          {scope === 'call_features'
                            ? `Learns ${parentSalutation}’s normal voice rhythm; discards raw audio immediately`
                            : scope === 'digest'
                              ? `Shares structured summary with ${child?.name || 'family'} every evening`
                              : 'Listens for distress phrases during active calls only'}
                        </div>
                      </div>
                      <button
                        type="button"
                        className={`btn btn-sm ${info.granted ? 'btn-primary' : 'btn-secondary'}`}
                        onClick={async () => {
                          await api('/api/consent', {
                            method: 'POST',
                            body: JSON.stringify({ parentId: selectedParentId, scope, granted: !info.granted }),
                          });
                          await refreshState();
                        }}
                      >
                        {info.granted ? 'Enabled' : 'Paused'}
                      </button>
                    </div>
                  ))}

                  <div className="mt-lg" style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      onClick={async () => {
                        await api('/api/jobs/run', { method: 'POST', body: JSON.stringify({}) });
                        await Promise.all([refreshState(), generateDigest()]);
                      }}
                    >
                      Run Scheduled Jobs Now
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => setShowTechDetails((v) => !v)}
                    >
                      {showTechDetails ? 'Hide Technical & ML Runtime Info' : 'Show Technical & ML Runtime Info'}
                    </button>
                    <a className="btn btn-secondary btn-sm" href="/api/docs" target="_blank" rel="noreferrer">
                      Open API Explorer (/api/docs)
                    </a>
                    <a className="btn btn-secondary btn-sm" href="/api/openapi.json" target="_blank" rel="noreferrer">
                      OpenAPI 3.1 JSON
                    </a>
                  </div>

                  {jobsStatus && (
                    <div className="slot-row mt-sm" style={{ display: 'block' }}>
                      <div className="small">
                        <strong>Background Scheduler:</strong>{' '}
                        {jobsStatus.workerRunning ? 'Running' : 'Idle'} · Digest Hour {jobsStatus.digestHourLocal}:00 ({jobsStatus.timezone})
                      </div>
                      {jobsStatus.lastRun && (
                        <div className="small muted mt-sm">
                          Last pass ({jobsStatus.lastRun.ranAt}): processed {jobsStatus.lastRun.parentsProcessed} parent(s) across {jobsStatus.lastRun.jobs.join(', ')}
                        </div>
                      )}
                    </div>
                  )}

                  {showTechDetails && state.mlRuntime && (
                    <div className="slot-row mt-sm" style={{ display: 'block' }}>
                      <div className="small"><strong>Runtime:</strong> Python {state.mlRuntime.pythonVersion} (venv: {String(state.mlRuntime.inVirtualEnv)}) · Strict Bearer Auth: {String(state.mlRuntime.requireAuth)}</div>
                      <div className="small mt-sm"><strong>KWS Model:</strong> {state.mlRuntime.kwsModel.architecture} ({state.mlRuntime.kwsModel.parameters} params)</div>
                      <div className="small mt-sm"><strong>Drift Models:</strong> {state.mlRuntime.driftModels.join(', ')}</div>
                      <div className="small mt-sm"><strong>OCR Gate:</strong> {state.mlRuntime.ocrPipeline.join(' → ')}</div>
                      <div className="small mt-sm"><strong>Sarvam:</strong> {state.integrations.sarvam.statusMessage}</div>
                      <div className="small"><strong>Twilio:</strong> {state.integrations.twilio.statusMessage}</div>
                      <div className="small"><strong>WhatsApp:</strong> {state.integrations.whatsapp.statusMessage}</div>
                    </div>
                  )}
                </section>

                <section className="card">
                  <div className="card-title-row">
                    <h2>Active Safety Guardrails (G1–G12)</h2>
                    <span className="badge badge-primary">Always On</span>
                  </div>
                  <div className="activity-list" style={{ maxHeight: 340, overflowY: 'auto' }}>
                    {state.guardrails.map((g) => (
                      <div key={g.id} className="slot-row" style={{ marginBottom: 0 }}>
                        <div>
                          <div style={{ fontWeight: 600, fontSize: 13.5 }}>{g.id} · {g.title}</div>
                          <div className="small muted">{g.rule}</div>
                        </div>
                      </div>
                    ))}
                  </div>
                </section>
              </div>

              <div className="grid-2 mt-lg">
                <section className="card">
                  <div className="card-title-row">
                    <h2>External Integration Keys (Optional)</h2>
                    <span className={`badge ${allExternalUnset ? 'badge-amber' : 'badge-green'}`}>
                      {allExternalUnset ? 'Key not set (Simulated)' : 'Configured'}
                    </span>
                  </div>
                  <p className="small muted">
                    App starts with zero keys. Add an optional free Gemini, Groq, or Sarvam key for live LLM conversations, or Twilio/WhatsApp keys for live calls &amp; digests.
                  </p>
                  <form
                    onSubmit={async (e) => {
                      e.preventDefault();
                      const payload = {};
                      Object.entries(keyDraft).forEach(([k, v]) => {
                        if (v !== '') payload[k] = v;
                      });
                      const res = await api('/api/settings/keys', { method: 'PUT', body: JSON.stringify(payload) });
                      setServiceKeysInfo(res);
                      setKeyDraft({
                        SARVAM_API_KEY: '',
                        GROQ_API_KEY: '',
                        GEMINI_API_KEY: '',
                        TWILIO_ACCOUNT_SID: '',
                        TWILIO_AUTH_TOKEN: '',
                        TWILIO_PHONE_NUMBER: '',
                        WHATSAPP_TOKEN: '',
                        WHATSAPP_PHONE_ID: '',
                      });
                      setKeySaveMsg('Integration keys updated live.');
                      await refreshState();
                    }}
                  >
                    {[
                      ['SARVAM_API_KEY', 'Sarvam AI Key (ASR/TTS/105B)'],
                      ['GROQ_API_KEY', 'Groq API Key (Free Fast Llama-3.3-70B Chat)'],
                      ['GEMINI_API_KEY', 'Google Gemini Key (Free Gemini 2.5 Flash Chat)'],
                      ['TWILIO_ACCOUNT_SID', 'Twilio Account SID'],
                      ['TWILIO_AUTH_TOKEN', 'Twilio Auth Token'],
                      ['TWILIO_PHONE_NUMBER', 'Twilio Phone Number'],
                      ['WHATSAPP_TOKEN', 'Meta WhatsApp Cloud Token'],
                      ['WHATSAPP_PHONE_ID', 'WhatsApp Phone Number ID'],
                    ].map(([field, label]) => {
                      const meta = serviceKeysInfo?.keys?.[field];
                      return (
                        <div key={field} style={{ marginBottom: 10 }}>
                          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                            <label className="field-label" style={{ marginBottom: 4 }}>{label}</label>
                            <span className={`badge ${meta?.configured ? 'badge-green' : 'badge-amber'}`} style={{ fontSize: 11 }}>
                              {meta?.configured ? `Set (${meta.masked})` : 'Key not set'}
                            </span>
                          </div>
                          <input
                            type={field.includes('PHONE') ? 'text' : 'password'}
                            placeholder={meta?.configured ? `Leave blank to keep ${meta.masked}` : `Enter ${field}...`}
                            value={keyDraft[field]}
                            onChange={(e) => setKeyDraft((prev) => ({ ...prev, [field]: e.target.value }))}
                          />
                        </div>
                      );
                    })}
                    <div className="composer-row mt-sm">
                      <button type="submit" className="btn btn-primary btn-sm">Save Keys</button>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={async () => {
                          await api('/api/settings/keys', {
                            method: 'PUT',
                            body: JSON.stringify({
                              SARVAM_API_KEY: '',
                              GROQ_API_KEY: '',
                              GEMINI_API_KEY: '',
                              TWILIO_ACCOUNT_SID: '',
                              TWILIO_AUTH_TOKEN: '',
                              TWILIO_PHONE_NUMBER: '',
                              WHATSAPP_TOKEN: '',
                              WHATSAPP_PHONE_ID: '',
                            }),
                          });
                          setKeySaveMsg('Cleared saved keys (back to local simulation).');
                          await refreshState();
                        }}
                      >
                        Clear All Keys
                      </button>
                      {keySaveMsg && <span className="small muted">{keySaveMsg}</span>}
                    </div>
                  </form>
                </section>

                <section className="card">
                  <div className="card-title-row">
                    <h2>AkelaSaathi REST API Keys (X-API-Key)</h2>
                    <span className="badge badge-blue">API Access</span>
                  </div>
                  <p className="small muted">
                    Create scoped <code>ak_live_...</code> keys for external services or scripts calling AkelaSaathi via <code>X-API-Key</code>.
                  </p>
                  <form
                    className="composer-row"
                    onSubmit={async (e) => {
                      e.preventDefault();
                      const res = await api('/api/keys', {
                        method: 'POST',
                        body: JSON.stringify({ name: newApiKeyName }),
                      });
                      setCreatedApiKeySecret(res.apiKey);
                      setNewApiKeyName('');
                      await refreshState();
                    }}
                  >
                    <input
                      type="text"
                      placeholder="Key label (e.g. Family Mobile App)"
                      value={newApiKeyName}
                      onChange={(e) => setNewApiKeyName(e.target.value)}
                      required
                    />
                    <button type="submit" className="btn btn-primary btn-sm">Generate Key</button>
                  </form>

                  {createdApiKeySecret && (
                    <div className="opener-callout mt-sm">
                      <div className="opener-callout-label">Copy New API Key (Shown Once)</div>
                      <code style={{ wordBreak: 'break-all', fontSize: 13 }}>{createdApiKeySecret}</code>
                    </div>
                  )}

                  <div className="activity-list mt-md">
                    {platformKeys.length ? (
                      platformKeys.map((k) => (
                        <div key={k.keyId} className="slot-row" style={{ marginBottom: 0 }}>
                          <div>
                            <div style={{ fontWeight: 600, fontSize: 13.5 }}>{k.name}</div>
                            <div className="small muted"><code>{k.keyPrefix}</code> · {k.scopes}</div>
                          </div>
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            onClick={async () => {
                              await api(`/api/keys/${k.keyId}`, { method: 'DELETE' });
                              await refreshState();
                            }}
                          >
                            Revoke
                          </button>
                        </div>
                      ))
                    ) : (
                      <p className="small muted">No platform API keys generated yet.</p>
                    )}
                  </div>
                </section>
              </div>
              </>
            )}
          </div>
        </div>
      </div>
    </>
  );
}
