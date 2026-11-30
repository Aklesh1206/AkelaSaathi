import React, { useEffect, useRef, useState } from 'react';
import { api, b64urlToBuf, bufToB64url } from '../api/client.js';

export default function BiometricLoginGate({ authStatus, theme, onSetTheme, onAuthenticated }) {
  const [selectedUser, setSelectedUser] = useState('rohan_caregiver');
  const [platformAvailable, setPlatformAvailable] = useState(false);
  const [statusMsg, setStatusMsg] = useState('');
  const [errMsg, setErrMsg] = useState('');
  const [busy, setBusy] = useState(false);
  const [cameraOpen, setCameraOpen] = useState(false);
  const videoRef = useRef(null);
  const streamRef = useRef(null);

  const userDisplayName = selectedUser === 'parent_maa_01' ? 'Kamla Devi (Maa)' : 'Rohan (Caregiver)';
  const hasPasskey = (authStatus?.enrolledPasskeys?.length || 0) > 0;
  const hasFace = (authStatus?.enrolledFaces?.length || 0) > 0;

  useEffect(() => {
    if (window.PublicKeyCredential?.isUserVerifyingPlatformAuthenticatorAvailable) {
      window.PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable()
        .then((ok) => setPlatformAvailable(Boolean(ok)))
        .catch(() => setPlatformAvailable(false));
    }
    return () => {
      streamRef.current?.getTracks().forEach((t) => t.stop());
    };
  }, []);

  const startCamera = async () => {
    setErrMsg('');
    if (!navigator.mediaDevices?.getUserMedia) {
      setErrMsg('Camera API unavailable in this browser. You can upload a face photo below.');
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'user', width: 480, height: 360 } });
      streamRef.current = stream;
      setCameraOpen(true);
      setTimeout(() => {
        if (videoRef.current) videoRef.current.srcObject = stream;
      }, 60);
    } catch {
      setErrMsg('Camera permission denied or no camera found. Use photo upload or device fingerprint.');
    }
  };

  const stopCamera = () => {
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    setCameraOpen(false);
  };

  const captureVideoBase64 = () => {
    const video = videoRef.current;
    if (!video || !video.videoWidth) return null;
    const canvas = document.createElement('canvas');
    canvas.width = 320;
    canvas.height = 240;
    canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL('image/png');
  };

  const handleWebAuthnRegister = async () => {
    setErrMsg('');
    setStatusMsg('');
    if (!window.PublicKeyCredential) {
      setErrMsg('WebAuthn is not supported in this browser.');
      return;
    }
    setBusy(true);
    try {
      const opts = await api('/api/auth/webauthn/register-options', {
        method: 'POST',
        body: JSON.stringify({ userId: selectedUser, displayName: userDisplayName, rpId: window.location.hostname || 'localhost' }),
      });
      const publicKey = {
        ...opts,
        challenge: b64urlToBuf(opts.challenge),
        user: { ...opts.user, id: b64urlToBuf(opts.user.id) },
        excludeCredentials: (opts.excludeCredentials || []).map((c) => ({ ...c, id: b64urlToBuf(c.id) })),
      };
      const cred = await navigator.credentials.create({ publicKey });
      const res = await api('/api/auth/webauthn/register-verify', {
        method: 'POST',
        body: JSON.stringify({
          id: cred.id,
          clientDataJSON: bufToB64url(cred.response.clientDataJSON),
          attestationObject: bufToB64url(cred.response.attestationObject),
          transports: cred.response.getTransports ? cred.response.getTransports() : ['internal'],
          displayName: userDisplayName,
        }),
      });
      setStatusMsg('Device fingerprint / biometric passkey enrolled!');
      await onAuthenticated(res.session);
    } catch (err) {
      setErrMsg(err.message || 'Biometric enrollment was cancelled or unsupported on this device.');
    } finally {
      setBusy(false);
    }
  };

  const handleWebAuthnLogin = async () => {
    setErrMsg('');
    setStatusMsg('');
    setBusy(true);
    try {
      const opts = await api('/api/auth/webauthn/login-options', {
        method: 'POST',
        body: JSON.stringify({ rpId: window.location.hostname || 'localhost' }),
      });
      const publicKey = {
        ...opts,
        challenge: b64urlToBuf(opts.challenge),
        allowCredentials: (opts.allowCredentials || []).map((c) => ({ ...c, id: b64urlToBuf(c.id) })),
      };
      const assertion = await navigator.credentials.get({ publicKey });
      const res = await api('/api/auth/webauthn/login-verify', {
        method: 'POST',
        body: JSON.stringify({
          id: assertion.id,
          clientDataJSON: bufToB64url(assertion.response.clientDataJSON),
        }),
      });
      await onAuthenticated(res.session);
    } catch (err) {
      setErrMsg(err.message || 'Biometric sign-in cancelled or failed.');
    } finally {
      setBusy(false);
    }
  };

  const submitFaceImage = async (mode, b64) => {
    if (!b64) {
      setErrMsg('Please start the camera or select a photo first.');
      return;
    }
    setErrMsg('');
    setStatusMsg('');
    setBusy(true);
    try {
      if (mode === 'enroll') {
        const res = await api('/api/auth/face/enroll', {
          method: 'POST',
          body: JSON.stringify({ imageBase64: b64, userId: selectedUser, displayName: userDisplayName }),
        });
        stopCamera();
        setStatusMsg('Face profile enrolled!');
        await onAuthenticated(res.session);
      } else {
        const res = await api('/api/auth/face/verify', {
          method: 'POST',
          body: JSON.stringify({ imageBase64: b64 }),
        });
        stopCamera();
        setStatusMsg(`Face verified (${Math.round(res.similarity * 100)}% match)`);
        await onAuthenticated(res.session);
      }
    } catch (err) {
      setErrMsg(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="auth-shell">
      <div className="auth-card">
        <div className="auth-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            <div className="brand-logo">AS</div>
            <div>
              <h1 style={{ margin: 0, fontSize: 21 }}>AkelaSaathi Biometric Sign-In</h1>
              <p className="muted small" style={{ margin: 0 }}>Verify with your device fingerprint, Windows Hello / Face ID, or live camera</p>
            </div>
          </div>
          <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <select value={selectedUser} onChange={(e) => setSelectedUser(e.target.value)} style={{ width: 'auto' }}>
              <option value="rohan_caregiver">Rohan (Family Caregiver)</option>
              <option value="parent_maa_01">Kamla Devi (Maa)</option>
            </select>
            <div className="theme-switch" role="group" aria-label="Color theme">
              <button
                type="button"
                className={`theme-opt ${theme === 'light' ? 'active' : ''}`}
                onClick={() => onSetTheme('light')}
              >
                ☀️ Light
              </button>
              <button
                type="button"
                className={`theme-opt ${theme === 'dark' ? 'active' : ''}`}
                onClick={() => onSetTheme('dark')}
              >
                🌙 Dark
              </button>
            </div>
          </div>
        </div>

        {errMsg && <div className="alert-box" style={{ marginTop: 0, marginBottom: 14 }}>{errMsg}</div>}
        {statusMsg && <div className="opener-callout" style={{ marginTop: 0, marginBottom: 14 }}>{statusMsg}</div>}

        <div className="auth-grid">
          <div className="auth-method-card">
            <div>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <strong style={{ fontSize: 15 }}>Device Fingerprint / Face ID</strong>
                <span className={`badge ${platformAvailable ? 'badge-green' : 'badge-amber'}`}>
                  {platformAvailable ? 'Sensor Ready' : 'WebAuthn'}
                </span>
              </div>
              <div className="biometric-icon-ring">👆</div>
              <p className="small muted" style={{ margin: 0 }}>
                Uses your device’s native Windows Hello, Touch ID, or Android Fingerprint/Face prompt via WebAuthn Passkeys.
              </p>
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              <button type="button" className="btn btn-primary" disabled={busy || !hasPasskey} onClick={handleWebAuthnLogin}>
                {hasPasskey ? 'Unlock with Device Fingerprint / Face' : 'No Passkey Enrolled Yet'}
              </button>
              <button type="button" className="btn btn-secondary" disabled={busy} onClick={handleWebAuthnRegister}>
                Enroll This Device's Fingerprint / Face
              </button>
            </div>
          </div>

          <div className="auth-method-card">
            <div>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <strong style={{ fontSize: 15 }}>Camera Face Verification</strong>
                <span className={`badge ${hasFace ? 'badge-green' : 'badge-blue'}`}>
                  {hasFace ? 'Face Enrolled' : 'Not Enrolled'}
                </span>
              </div>
              <div className="camera-stage mt-sm">
                {cameraOpen ? (
                  <>
                    <video ref={videoRef} className="camera-video" autoPlay playsInline muted />
                    <div className="face-guide-ring" />
                  </>
                ) : (
                  <div style={{ textAlign: 'center', padding: 16 }}>
                    <div style={{ fontSize: 32 }}>📷</div>
                    <div className="small muted">Start camera to align your face</div>
                  </div>
                )}
              </div>
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {!cameraOpen ? (
                <button type="button" className="btn btn-secondary" onClick={startCamera}>
                  Open Camera for Face Check
                </button>
              ) : (
                <div style={{ display: 'flex', gap: 8 }}>
                  <button
                    type="button"
                    className="btn btn-primary"
                    style={{ flex: 1 }}
                    disabled={busy || !hasFace}
                    onClick={() => submitFaceImage('verify', captureVideoBase64())}
                  >
                    Verify Face
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    style={{ flex: 1 }}
                    disabled={busy}
                    onClick={() => submitFaceImage('enroll', captureVideoBase64())}
                  >
                    Enroll Face
                  </button>
                </div>
              )}
              <label className="btn btn-secondary btn-sm" style={{ width: '100%' }}>
                {hasFace ? 'Or Verify Using Face Photo' : 'Or Enroll Using Face Photo'}
                <input
                  type="file"
                  accept="image/*"
                  style={{ display: 'none' }}
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (!file) return;
                    const reader = new FileReader();
                    reader.onload = () => submitFaceImage(hasFace ? 'verify' : 'enroll', reader.result);
                    reader.readAsDataURL(file);
                  }}
                />
              </label>
            </div>
          </div>
        </div>

        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 18, flexWrap: 'wrap', gap: 10 }}>
          <span className="small muted">All biometric templates stay locally inside SQLite on this device.</span>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={busy}
            onClick={async () => {
              setBusy(true);
              try {
                const res = await api('/api/auth/demo-login', {
                  method: 'POST',
                  body: JSON.stringify({ userId: selectedUser, displayName: userDisplayName }),
                });
                await onAuthenticated(res.session);
              } finally {
                setBusy(false);
              }
            }}
          >
            Continue as Demo Caregiver →
          </button>
        </div>
      </div>
    </div>
  );
}
