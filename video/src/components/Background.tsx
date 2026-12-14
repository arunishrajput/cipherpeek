import React from "react";
import { AbsoluteFill, useCurrentFrame } from "remotion";
import { C } from "../lib/theme";

/** Navy ink, a slow-drifting measurement grid, a soft vignette and a little film grain. */
export const Background: React.FC = () => {
  const f = useCurrentFrame();
  const drift = (f * 0.25) % 60;
  return (
    <AbsoluteFill style={{ background: `radial-gradient(ellipse 80% 70% at 50% 42%, #131d31 0%, ${C.ink} 55%, ${C.ink2} 100%)` }}>
      <svg width="100%" height="100%" style={{ position: "absolute", opacity: 0.5 }}>
        <defs>
          <pattern id="grid" width="60" height="60" patternUnits="userSpaceOnUse" patternTransform={`translate(${-drift} ${drift * 0.5})`}>
            <path d="M 60 0 L 0 0 0 60" fill="none" stroke={C.slate2} strokeWidth="1" />
          </pattern>
          <radialGradient id="gridFade" cx="50%" cy="45%" r="65%">
            <stop offset="0%" stopColor="white" stopOpacity="0.55" />
            <stop offset="100%" stopColor="white" stopOpacity="0" />
          </radialGradient>
          <mask id="gridMask">
            <rect width="100%" height="100%" fill="url(#gridFade)" />
          </mask>
        </defs>
        <rect width="100%" height="100%" fill="url(#grid)" mask="url(#gridMask)" />
      </svg>
      <svg width="100%" height="100%" style={{ position: "absolute", opacity: 0.06, mixBlendMode: "screen" }}>
        <filter id="grain">
          <feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" seed={f % 12} stitchTiles="stitch" />
          <feColorMatrix type="saturate" values="0" />
        </filter>
        <rect width="100%" height="100%" filter="url(#grain)" />
      </svg>
      <AbsoluteFill style={{ background: "radial-gradient(ellipse 100% 90% at 50% 50%, transparent 60%, rgba(5,8,15,0.65) 100%)" }} />
    </AbsoluteFill>
  );
};
