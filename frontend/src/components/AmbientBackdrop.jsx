import React from 'react';

export default function AmbientBackdrop() {
  return (
    <div className="ambient-backdrop" aria-hidden="true">
      <div className="ambient-orb ambient-orb-1" />
      <div className="ambient-orb ambient-orb-2" />
      <svg className="ambient-waves" viewBox="0 0 1440 220" preserveAspectRatio="none">
        <path
          className="wave-path"
          d="M0,140 C240,70 480,200 720,130 C960,60 1200,180 1440,120"
        />
        <path
          className="wave-path wave-path-2"
          d="M0,165 C280,115 520,210 780,150 C1040,90 1240,190 1440,145"
        />
      </svg>
    </div>
  );
}
