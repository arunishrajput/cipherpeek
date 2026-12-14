import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { LogoMark } from "../components/Logo";
import { enter, ramp, scramble } from "../lib/anim";
import { C, CLAMP, F } from "../lib/theme";

export const Title: React.FC<{ dur: number }> = ({ dur }) => {
  const f = useCurrentFrame();
  const out = interpolate(f, [dur - 10, dur], [1, 0], CLAMP);
  const grow = ramp(f, 0, 14);
  return (
    <AbsoluteFill style={{ alignItems: "center", justifyContent: "center", opacity: out }}>
      <div style={{ display: "flex", alignItems: "center", gap: 34, scale: String(interpolate(f, [0, dur], [0.97, 1.03])) }}>
        <LogoMark size={150} grow={grow} />
        <span style={{ fontFamily: F.display, fontWeight: 700, fontSize: 210, letterSpacing: "0.06em", color: C.chalk, lineHeight: 1 }}>
          {scramble("CIPHERPEEK", f, 2, 22, "title")}
        </span>
      </div>
      <div style={{ marginTop: 26, fontFamily: F.ui, fontSize: 34, color: C.mute, ...enter(f, 14, { dur: 14 }) }}>
        Website fingerprinting — the attack, the defenses, and what they cost.
      </div>
    </AbsoluteFill>
  );
};
