import React from "react";
import { C, F } from "../lib/theme";

/** The dashboard's mark: two outgoing (amber) and two incoming (azure) packet bars. `grow` 0→1 animates them. */
export const LogoMark: React.FC<{ size?: number; grow?: number }> = ({ size = 40, grow = 1 }) => {
  const bars: [number, number, string][] = [
    [0, 0.55, C.amber],
    [1, -0.85, C.azure],
    [2, 1, C.amber],
    [3, -0.6, C.azure],
  ];
  const w = size / 7;
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`}>
      <line x1={0} x2={size} y1={size / 2} y2={size / 2} stroke={C.rule} strokeWidth={1} />
      {bars.map(([i, h, col]) => {
        const hh = Math.abs(h) * (size / 2 - 1) * grow;
        return <rect key={i} x={w * 0.6 + i * w * 1.6} y={h > 0 ? size / 2 - hh : size / 2} width={w} height={hh} fill={col} rx={0.5} />;
      })}
    </svg>
  );
};

export const Wordmark: React.FC<{ size?: number; text?: string; spacing?: number }> = ({ size = 32, text = "CIPHERPEEK", spacing = 0.06 }) => (
  <span style={{ fontFamily: F.display, fontWeight: 700, fontSize: size, letterSpacing: `${spacing}em`, color: C.chalk, lineHeight: 1 }}>{text}</span>
);
