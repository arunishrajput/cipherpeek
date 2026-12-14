import React from "react";
import { C, F } from "../lib/theme";
import { label as labelOf, file as fileOf } from "../lib/data";

/** Source footnote: "results/exp1/metrics.json · LIVE". Every on-screen number carries one. */
export const Source: React.FC<{ k?: string; text?: string; style?: React.CSSProperties; align?: "left" | "right" | "center" }> = ({ k, text, style, align = "left" }) => {
  const lab = k ? labelOf(k) : undefined;
  const col = lab === "SIMULATED" ? C.sim : C.ok;
  return (
    <div style={{ fontFamily: F.mono, fontSize: 17, color: C.dim, letterSpacing: "0.02em", textAlign: align, ...style }}>
      {k && (
        <span style={{ color: col, border: `1px solid ${col}`, borderRadius: 3, padding: "1px 6px", marginRight: 10, fontSize: 14, letterSpacing: "0.08em" }}>
          {lab}
        </span>
      )}
      {text ?? (k ? fileOf(k) : "")}
    </div>
  );
};

export const Pill: React.FC<{ children: React.ReactNode; color?: string; fill?: boolean; style?: React.CSSProperties; size?: number }> = ({ children, color = C.mute, fill = false, style, size = 20 }) => (
  <span
    style={{
      display: "inline-flex",
      alignItems: "center",
      gap: 8,
      fontFamily: F.mono,
      fontSize: size,
      letterSpacing: "0.1em",
      textTransform: "uppercase",
      color: fill ? C.ink : color,
      background: fill ? color : "transparent",
      border: `1.5px solid ${color}`,
      borderRadius: 4,
      padding: "5px 12px",
      whiteSpace: "nowrap",
      ...style,
    }}
  >
    {children}
  </span>
);

export const Panel: React.FC<{ children: React.ReactNode; style?: React.CSSProperties; accent?: string }> = ({ children, style, accent }) => (
  <div
    style={{
      background: "rgba(24,34,53,0.78)",
      border: `1px solid ${C.rule}`,
      borderTop: accent ? `3px solid ${accent}` : `1px solid ${C.rule}`,
      borderRadius: 6,
      boxShadow: "0 20px 60px rgba(0,0,0,0.35)",
      ...style,
    }}
  >
    {children}
  </div>
);

export const Kicker: React.FC<{ children: React.ReactNode; color?: string; style?: React.CSSProperties }> = ({ children, color = C.mute, style }) => (
  <div style={{ fontFamily: F.mono, fontSize: 19, letterSpacing: "0.16em", textTransform: "uppercase", color, ...style }}>{children}</div>
);

/** A two-position toggle like the dashboard's tunnel-mode switch. p 0→1 slides from `from` to `to`. */
export const ModeSwitch: React.FC<{ from: string; to: string; p: number; color: string }> = ({ from, to, p, color }) => (
  <div style={{ display: "flex", alignItems: "center", gap: 14, fontFamily: F.mono, fontSize: 20, color: C.mute }}>
    <span style={{ opacity: 1 - p * 0.6 }}>{from}</span>
    <div style={{ width: 74, height: 34, borderRadius: 17, background: p > 0.5 ? color : C.slate2, border: `1.5px solid ${p > 0.5 ? color : C.rule}`, position: "relative" }}>
      <div style={{ position: "absolute", top: 3, left: 3 + p * 40, width: 26, height: 26, borderRadius: 13, background: C.chalk, boxShadow: "0 2px 8px rgba(0,0,0,0.4)" }} />
    </div>
    <span style={{ color: p > 0.5 ? color : C.mute, fontWeight: 700 }}>{to}</span>
  </div>
);

/** "ACT 2" + a mode pill, top-left of the act scenes. */
export const ActHeader: React.FC<{ act: string; mode: string; color: string; style?: React.CSSProperties; children?: React.ReactNode }> = ({ act, mode, color, style, children }) => (
  <div style={{ position: "absolute", left: 160, top: 112, display: "flex", alignItems: "center", gap: 26, ...style }}>
    <span style={{ fontFamily: F.display, fontWeight: 700, fontSize: 66, color: C.chalk, letterSpacing: "0.04em", lineHeight: 1 }}>{act}</span>
    <Pill color={color} size={21}>
      {mode}
    </Pill>
    {children}
  </div>
);
