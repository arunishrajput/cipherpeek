import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { LogoMark } from "../components/Logo";
import { TraceBars } from "../components/TraceBars";
import { LockIcon } from "../components/icons";
import { enter, pop, ramp, scramble } from "../lib/anim";
import { beatsFor } from "../lib/beats";
import { traces } from "../lib/data";
import { C, CLAMP, EIO, F } from "../lib/theme";

export const S9Close: React.FC<{ dur: number }> = ({ dur }) => {
  const f = useCurrentFrame();
  const { beat, beatEnd } = beatsFor("s9_close");
  const bEss = beat("essential.");
  const bBut = beat("But");
  const bInv = beat("invisibility.");
  const bCp = beat("CipherPeek");
  const bShape = beat("shape");
  const bCosts = beat("costs");
  const bEnd = beatEnd("it.");

  const out1 = ramp(f, bCp - 8, bCp + 8, EIO);
  const black = interpolate(f, [dur - 22, dur - 2], [0, 1], CLAMP);

  return (
    <AbsoluteFill>
      {/* lock and its shadow */}
      <AbsoluteFill style={{ opacity: 1 - out1, scale: String(1 - out1 * 0.08) }}>
        <div style={{ position: "absolute", left: 960 - 80, top: 170, ...pop(f, 2, 16) }}>
          <LockIcon size={160} color={C.ok} stroke={2.4} />
        </div>
        <div style={{ position: "absolute", left: 0, width: 1920, top: 350, textAlign: "center", fontFamily: F.mono, fontSize: 22, letterSpacing: "0.16em", color: C.ok, ...enter(f, bEss - 10) }}>
          ENCRYPTION IS ESSENTIAL
        </div>
        <div style={{ position: "absolute", left: 360, top: 400, opacity: ramp(f, bBut - 4, bBut + 10) }}>
          <TraceBars packets={traces.m0_github.packets} tMax={3.8} bins={170} width={1200} height={260} reveal={ramp(f, bBut - 4, bInv + 12, EIO)} opacity={0.75} playhead={false} />
        </div>
        <div style={{ position: "absolute", left: 0, width: 1920, top: 690, textAlign: "center", fontFamily: F.display, fontWeight: 700, fontSize: 120, color: C.chalk, lineHeight: 1, ...enter(f, bInv - 6, { dy: 20 }) }}>
          BUT IT ISN'T <span style={{ color: C.amber }}>INVISIBILITY.</span>
        </div>
      </AbsoluteFill>

      {/* sign-off */}
      <AbsoluteFill style={{ alignItems: "center", justifyContent: "center", paddingBottom: 90, opacity: ramp(f, bCp - 2, bCp + 10) }}>
        <div style={{ display: "flex", alignItems: "center", gap: 30 }}>
          <LogoMark size={120} grow={ramp(f, bCp, bCp + 16)} />
          <span style={{ fontFamily: F.display, fontWeight: 700, fontSize: 180, letterSpacing: "0.06em", color: C.chalk, lineHeight: 1 }}>{scramble("CIPHERPEEK", f, bCp, bCp + 20, "end")}</span>
        </div>
        <div style={{ marginTop: 26, fontFamily: F.ui, fontSize: 34, color: C.mute, textAlign: "center" }}>
          <span style={enter(f, bShape - 4)}>How much the shape of traffic reveals</span>
          <span style={enter(f, bCosts - 6)}>, and what it costs to hide it.</span>
        </div>
        <div style={{ marginTop: 46, fontFamily: F.ui, fontSize: 24, color: C.chalk, ...enter(f, bEnd + 4) }}>
          Website-fingerprinting attack · traffic-morphing tunnel · live SOC dashboard
        </div>
        <div style={{ marginTop: 14, fontFamily: F.mono, fontSize: 19, letterSpacing: "0.12em", color: C.mute, ...enter(f, bEnd + 10) }}>
          TEAM SECURA · SIT CYBERSECURITY PROJECT EXPO · PRIVACY, FORENSICS AND AWARENESS
        </div>
      </AbsoluteFill>
      <div style={{ position: "absolute", left: 0, width: 1920, bottom: 64, textAlign: "center", fontFamily: F.mono, fontSize: 16, color: C.dim, ...enter(f, bEnd + 28) }}>
        All numbers are our own measurements on our dataset (12 sites, one network, one browser build) · docs/RESULTS.md
      </div>
      <AbsoluteFill style={{ background: "#000", opacity: black }} />
    </AbsoluteFill>
  );
};
