import React from 'react';

export function DriftChart({ history, onHover }) {
  if (!history || !history.length) {
    return <p className="small muted">Collecting initial 10-call baseline.</p>;
  }
  const width = 540;
  const height = 175;
  const pad = 26;
  const maxVal = 5;
  const xStep = history.length > 1 ? (width - 2 * pad) / (history.length - 1) : 0;

  const lineFor = (group, color) => {
    const pts = history
      .map((row, idx) => {
        const val = Math.min(maxVal, row.groups?.[group]?.cusum ?? 0);
        const x = pad + idx * xStep;
        const y = height - pad - (val / maxVal) * (height - 2 * pad);
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(' ');
    return <polyline fill="none" stroke={color} strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" points={pts} />;
  };

  const threshY = height - pad - (4 / maxVal) * (height - 2 * pad);
  return (
    <div style={{ background: 'var(--surface-muted)', borderRadius: 10, padding: 12, border: '1px solid var(--border)' }}>
      <svg viewBox={`0 0 ${width} ${height}`} width="100%" height="175" role="img" aria-label="Voice Wellbeing Trend">
        <line x1={pad} y1={threshY} x2={width - pad} y2={threshY} stroke="#ef4444" strokeDasharray="5,4" />
        <text x={pad + 4} y={threshY - 5} fontSize="11" fill="#ef4444">Noticeable change threshold</text>
        {lineFor('prosody', '#0f766e')}
        {lineFor('timing', '#2563eb')}
        {lineFor('word_choice', '#d97706')}
        {history.map((row, idx) => {
          const val = Math.min(maxVal, row.groups?.prosody?.cusum ?? 0);
          const x = pad + idx * xStep;
          const y = height - pad - (val / maxVal) * (height - 2 * pad);
          return (
            <circle
              key={row.date + idx}
              cx={x}
              cy={y}
              r="5"
              fill="#0f766e"
              style={{ cursor: 'pointer' }}
              onMouseEnter={() => onHover(row)}
            />
          );
        })}
      </svg>
      <div style={{ display: 'flex', gap: 16, fontSize: 12, marginTop: 4 }}>
        <span style={{ color: '#0f766e' }}>● Voice Tone</span>
        <span style={{ color: '#2563eb' }}>● Speech Pacing</span>
        <span style={{ color: '#d97706' }}>● Word Choice</span>
      </div>
    </div>
  );
}

export function ReplayChart({ curve, onHover }) {
  const width = 520;
  const height = 165;
  const pad = 24;
  const xStep = (width - 2 * pad) / Math.max(1, curve.length - 1);

  const poly = (key, color) => {
    const pts = curve
      .map((row, idx) => {
        const x = pad + idx * xStep;
        const y = height - pad - row[key] * (height - 2 * pad);
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(' ');
    return <polyline fill="none" stroke={color} strokeWidth="2.5" strokeLinecap="round" points={pts} />;
  };

  return (
    <div style={{ background: 'var(--surface-muted)', borderRadius: 10, padding: 12, border: '1px solid var(--border)' }}>
      <svg viewBox={`0 0 ${width} ${height}`} width="100%" height="165">
        {poly('linucbAvgReward', '#0f766e')}
        {poly('fixedAvgReward', '#d97706')}
        {poly('randomAvgReward', '#6b7280')}
        {curve.map((row, idx) => {
          const x = pad + idx * xStep;
          const y = height - pad - row.linucbAvgReward * (height - 2 * pad);
          return (
            <circle
              key={row.day}
              cx={x}
              cy={y}
              r="4"
              fill="#0f766e"
              style={{ cursor: 'pointer' }}
              onMouseEnter={() => onHover(row)}
            />
          );
        })}
      </svg>
      <div style={{ display: 'flex', gap: 16, fontSize: 12, marginTop: 4 }}>
        <span style={{ color: '#0f766e' }}>● Adaptive Schedule</span>
        <span style={{ color: '#d97706' }}>● Fixed 6 PM</span>
        <span style={{ color: '#6b7280' }}>● Random</span>
      </div>
    </div>
  );
}
