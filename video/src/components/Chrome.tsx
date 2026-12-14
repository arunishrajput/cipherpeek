import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { scramble } from "../lib/anim";
import { C, CLAMP, F } from "../lib/theme";
import { BLOCKS, CHAPTERS, TOTAL_FRAMES } from "../timeline";
import { LogoMark } from "./Logo";

/** Top-left wordmark + chapter, bottom progress hairline. Hidden during the hook, title and end card. */
export const HUD: React.FC = () => {
  const f = useCurrentFrame();
  const cur = [...BLOCKS].reverse().find((b) => f >= b.from) ?? BLOCKS[0];
  const s2 = BLOCKS.find((b) => b.id === "s2_concept")!;
  const last = BLOCKS[BLOCKS.length - 1];
  const show = interpolate(f, [s2.from + 4, s2.from + 20, last.from + last.preroll - 10, last.from + last.preroll + 6], [0, 1, 1, 0], CLAMP);
  const ch = CHAPTERS[cur.id];
  const text = `${ch.num} · ${ch.title}`.toUpperCase();
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      <div style={{ position: "absolute", left: 62, top: 40, display: "flex", alignItems: "center", gap: 14, opacity: show }}>
        <LogoMark size={30} />
        <span style={{ fontFamily: F.display, fontWeight: 700, fontSize: 26, letterSpacing: "0.08em", color: C.chalk }}>CIPHERPEEK</span>
        <span style={{ width: 1, height: 22, background: C.rule, margin: "0 6px" }} />
        <span style={{ fontFamily: F.mono, fontSize: 17, letterSpacing: "0.14em", color: C.mute }}>{scramble(text, f, cur.from, cur.from + 14, cur.id)}</span>
      </div>
      <div style={{ position: "absolute", right: 64, top: 44, fontFamily: F.mono, fontSize: 15, letterSpacing: "0.14em", color: C.dim, opacity: show }}>
        TEAM SECURA · SIT CYBERSECURITY PROJECT EXPO
      </div>
      <div style={{ position: "absolute", left: 0, bottom: 0, height: 3, width: `${(f / TOTAL_FRAMES) * 100}%`, background: C.amber, opacity: 0.55 }} />
    </AbsoluteFill>
  );
};

/** A scanner line that sweeps across at every scene change. */
export const Wipes: React.FC = () => {
  const f = useCurrentFrame();
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      {BLOCKS.slice(1).map((b) => {
        const a = b.from - 9;
        const z = b.from + 9;
        if (f < a || f > z) return null;
        const x = interpolate(f, [a, z], [-260, 2180], CLAMP);
        const op = interpolate(f, [a, a + 3, z - 3, z], [0, 1, 1, 0], CLAMP);
        return (
          <div key={b.id} style={{ position: "absolute", top: 0, bottom: 0, left: x - 220, width: 226, opacity: op }}>
            <div style={{ position: "absolute", inset: 0, background: `linear-gradient(90deg, transparent, rgba(255,176,0,0.10) 70%, rgba(255,176,0,0.28))` }} />
            <div style={{ position: "absolute", right: 0, top: 0, bottom: 0, width: 3, background: C.amber, boxShadow: `0 0 24px 6px rgba(255,176,0,0.55)` }} />
          </div>
        );
      })}
    </AbsoluteFill>
  );
};

/** Wrapper for each scene: fade in/out at its edges and a slow push-in for life. */
export const SceneShell: React.FC<{ dur: number; children: React.ReactNode; zoom?: number }> = ({ dur, children, zoom = 0.025 }) => {
  const f = useCurrentFrame();
  const op = interpolate(f, [0, 8, dur - 8, dur], [0, 1, 1, 0], CLAMP);
  const s = interpolate(f, [0, dur], [1, 1 + zoom], CLAMP);
  return <AbsoluteFill style={{ opacity: op, scale: String(s) }}>{children}</AbsoluteFill>;
};
