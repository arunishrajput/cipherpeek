import React from "react";
import { C } from "../lib/theme";

type P = { size?: number; color?: string; stroke?: number; style?: React.CSSProperties };

export const LockIcon: React.FC<P & { open?: number }> = ({ size = 48, color = C.chalk, stroke = 3, style, open = 0 }) => (
  <svg width={size} height={size} viewBox="0 0 48 48" fill="none" stroke={color} strokeWidth={stroke} strokeLinecap="round" strokeLinejoin="round" style={style}>
    <path d={`M15 22 V15 a9 9 0 0 1 18 0 V${22 - open * 8}`} />
    <rect x="9" y="22" width="30" height="21" rx="3" fill={color} fillOpacity={0.12} />
    <circle cx="24" cy="31" r="2.6" fill={color} />
    <path d="M24 33.5 V37" />
  </svg>
);

export const EyeIcon: React.FC<P> = ({ size = 48, color = C.chalk, stroke = 3, style }) => (
  <svg width={size} height={size} viewBox="0 0 48 48" fill="none" stroke={color} strokeWidth={stroke} strokeLinecap="round" strokeLinejoin="round" style={style}>
    <path d="M3 24 C10 12 18 9 24 9 C30 9 38 12 45 24 C38 36 30 39 24 39 C18 39 10 36 3 24 Z" />
    <circle cx="24" cy="24" r="7" fill={color} fillOpacity={0.2} />
    <circle cx="24" cy="24" r="2.5" fill={color} />
  </svg>
);

export const GlobeIcon: React.FC<P> = ({ size = 48, color = C.chalk, stroke = 2.5, style }) => (
  <svg width={size} height={size} viewBox="0 0 48 48" fill="none" stroke={color} strokeWidth={stroke} style={style}>
    <circle cx="24" cy="24" r="19" />
    <ellipse cx="24" cy="24" rx="8" ry="19" />
    <path d="M5 24 H43 M8 14 H40 M8 34 H40" />
  </svg>
);

export const LaptopIcon: React.FC<P> = ({ size = 48, color = C.chalk, stroke = 2.5, style }) => (
  <svg width={size} height={size} viewBox="0 0 48 48" fill="none" stroke={color} strokeWidth={stroke} strokeLinejoin="round" style={style}>
    <rect x="9" y="10" width="30" height="21" rx="2" fill={color} fillOpacity={0.08} />
    <path d="M4 37 H44 L41 33 H7 Z" />
    <path d="M14 16 H28 M14 21 H34 M14 26 H24" strokeWidth={1.6} opacity={0.7} />
  </svg>
);

export const ServerIcon: React.FC<P> = ({ size = 48, color = C.chalk, stroke = 2.5, style }) => (
  <svg width={size} height={size} viewBox="0 0 48 48" fill="none" stroke={color} strokeWidth={stroke} style={style}>
    <rect x="9" y="8" width="30" height="13" rx="2" fill={color} fillOpacity={0.08} />
    <rect x="9" y="27" width="30" height="13" rx="2" fill={color} fillOpacity={0.08} />
    <circle cx="15" cy="14.5" r="1.6" fill={color} />
    <circle cx="15" cy="33.5" r="1.6" fill={color} />
  </svg>
);

export const CheckIcon: React.FC<P> = ({ size = 28, color = C.ok, stroke = 4, style }) => (
  <svg width={size} height={size} viewBox="0 0 28 28" fill="none" stroke={color} strokeWidth={stroke} strokeLinecap="round" strokeLinejoin="round" style={style}>
    <path d="M5 14.5 L11.5 21 L23 7.5" />
  </svg>
);

export const TreeIcon: React.FC<P> = ({ size = 48, color = C.chalk, stroke = 2.5, style }) => (
  <svg width={size} height={size} viewBox="0 0 48 48" fill="none" stroke={color} strokeWidth={stroke} strokeLinecap="round" style={style}>
    <circle cx="24" cy="8" r="4" fill={color} fillOpacity={0.25} />
    <circle cx="12" cy="24" r="4" fill={color} fillOpacity={0.25} />
    <circle cx="36" cy="24" r="4" fill={color} fillOpacity={0.25} />
    <circle cx="6" cy="40" r="3.5" fill={color} fillOpacity={0.25} />
    <circle cx="18" cy="40" r="3.5" fill={color} fillOpacity={0.25} />
    <circle cx="30" cy="40" r="3.5" fill={color} fillOpacity={0.25} />
    <circle cx="42" cy="40" r="3.5" fill={color} fillOpacity={0.25} />
    <path d="M21 11 L14 21 M27 11 L34 21 M10 28 L7 36.5 M14 28 L17 36.5 M34 28 L31 36.5 M38 28 L41 36.5" />
  </svg>
);

export const Cursor: React.FC<P> = ({ size = 40, style }) => (
  <svg width={size} height={size} viewBox="0 0 40 40" style={style}>
    <path d="M6 3 L6 32 L13.5 25 L19 37 L24 34.5 L18.5 23 L29 23 Z" fill={C.chalk} stroke={C.ink} strokeWidth={2} strokeLinejoin="round" />
  </svg>
);
