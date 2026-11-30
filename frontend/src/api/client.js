/**
 * Centralized AkelaSaathi API client & audio/biometric encoding utilities.
 */

export async function api(url, options = {}) {
  const token = localStorage.getItem('akelasaathi_auth_token');
  const headers = {
    'Content-Type': 'application/json',
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(options.headers || {}),
  };
  const res = await fetch(url, { ...options, headers });
  const data = await res.json();
  if (!res.ok) {
    throw new Error(data.error || `Request failed (${res.status})`);
  }
  return data;
}

export function b64urlToBuf(b64url) {
  const pad = '='.repeat((4 - (b64url.length % 4)) % 4);
  const b64 = (b64url + pad).replace(/-/g, '+').replace(/_/g, '/');
  const raw = atob(b64);
  const bytes = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i += 1) bytes[i] = raw.charCodeAt(i);
  return bytes.buffer;
}

export function bufToB64url(buf) {
  const bytes = new Uint8Array(buf);
  let bin = '';
  for (let i = 0; i < bytes.length; i += 1) bin += String.fromCharCode(bytes[i]);
  return btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

export function encodeWavFromFloat32(samples, sampleRate) {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  const writeStr = (offset, str) => {
    for (let i = 0; i < str.length; i += 1) view.setUint8(offset + i, str.charCodeAt(i));
  };
  writeStr(0, 'RIFF');
  view.setUint32(4, 36 + samples.length * 2, true);
  writeStr(8, 'WAVE');
  writeStr(12, 'fmt ');
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, 'data');
  view.setUint32(40, samples.length * 2, true);
  let offset = 44;
  for (let i = 0; i < samples.length; i += 1) {
    const clamped = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(offset, clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff, true);
    offset += 2;
  }
  const bytes = new Uint8Array(buffer);
  let bin = '';
  for (let i = 0; i < bytes.length; i += 1) bin += String.fromCharCode(bytes[i]);
  return btoa(bin);
}

let _activeAudio = null;

export function playBase64Audio(audioBase64, mimeType = 'audio/mpeg') {
  return new Promise((resolve, reject) => {
    try {
      if (_activeAudio) {
        _activeAudio.pause();
        _activeAudio = null;
      }
      const audio = new Audio(`data:${mimeType};base64,${audioBase64}`);
      _activeAudio = audio;
      audio.onended = () => {
        if (_activeAudio === audio) _activeAudio = null;
        resolve();
      };
      audio.onerror = (e) => reject(e);
      audio.play().catch(reject);
    } catch (err) {
      reject(err);
    }
  });
}

export function rankHindiVoices(voices = []) {
  const score = (v) => {
    const lang = (v.lang || '').toLowerCase();
    const name = (v.name || '').toLowerCase();
    let s = 0;
    if (lang === 'hi-in' || lang.startsWith('hi')) s += 50;
    else if (lang === 'en-in') s += 20;
    if (name.includes('natural') || name.includes('online')) s += 40;
    if (name.includes('swara') || name.includes('madhur') || name.includes('google हिन्दी') || name.includes('google hindi')) s += 35;
    if (v.localService === false) s += 10;
    return s;
  };
  return voices
    .filter((v) => {
      const lang = (v.lang || '').toLowerCase();
      return lang.startsWith('hi') || lang === 'en-in';
    })
    .sort((a, b) => score(b) - score(a));
}

export function formatEventHuman(evt, parentLabel = 'Maa') {
  const p = evt.payload || {};
  switch (evt.type) {
    case 'medicine_confirmed':
      return {
        icon: '💊',
        title: `Medicine taken: ${p.drug_name || 'Scheduled dose'}`,
        desc: p.how === 'strip_verified' ? 'Verified via camera strip check' : `Confirmed by ${parentLabel} on voice call`,
      };
    case 'strip_verified':
      return {
        icon: '✅',
        title: `Strip verified: ${p.drug_name || ''} ${p.strength || ''}`,
        desc: `Expiry ${p.expiry || 'OK'} matched family schedule`,
      };
    case 'strip_mismatch':
      return {
        icon: '⚠️',
        title: `Strip check flagged: ${p.drug_name || 'Medicine'}`,
        desc: `Status: ${String(p.result || 'needs review').replace(/_/g, ' ')} — family check recommended`,
      };
    case 'call_completed':
      return {
        icon: '📞',
        title: `Voice check-in completed (${p.slot || 'evening'})`,
        desc: `Spoke for ${p.duration_s || 90}s · Audio quality ${p.quality_ok ? 'good' : 'noisy'}`,
      };
    case 'parent_request':
      return { icon: '💬', title: `Note from ${parentLabel}`, desc: p.label || 'Shared a request for family' };
    case 'hold_back':
      return { icon: '🔒', title: 'Private moment kept confidential', desc: `${parentLabel} asked not to share this item in the family digest` };
    case 'drift_flag':
      return { icon: '📈', title: 'Gentle voice pattern shift noticed', desc: 'Softer/quieter voice over 5+ days — suggested a caring call' };
    case 'distress_trigger':
      return { icon: '🚨', title: `Safety phrase heard: "${p.keyword || 'help'}"`, desc: 'Confirmation check initiated immediately' };
    case 'escalation_step':
      return { icon: '🛡️', title: `Safety check update: ${String(p.level || '').replace(/_/g, ' ')}`, desc: String(p.outcome || p.result || 'Logged').replace(/_/g, ' ') };
    case 'consent_change':
      return { icon: '🔐', title: 'Privacy setting updated', desc: `${String(p.scope || '').replace(/_/g, ' ')} turned ${p.granted ? 'ON' : 'OFF'}` };
    case 'family_call_requested':
      return { icon: '📲', title: 'Family requested live call', desc: 'Child replied "call now" to evening update' };
    default:
      return { icon: '•', title: evt.type.replace(/_/g, ' '), desc: 'Logged in activity timeline' };
  }
}
