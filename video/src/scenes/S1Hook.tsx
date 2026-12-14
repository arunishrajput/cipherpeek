import React from "react";
import { AbsoluteFill, interpolate, random, useCurrentFrame } from "remotion";
import { TraceBars } from "../components/TraceBars";
import { LockIcon } from "../components/icons";
import { enter, pop, ramp, scramble } from "../lib/anim";
import { beatsFor } from "../lib/beats";
import { traces } from "../lib/data";
import { C, CLAMP, EIO, F } from "../lib/theme";

// A generic page request; illustration only, no real site.
const PLAIN = ["GET / HTTP/2", "accept: text/html", "cookie: session=…", "<!doctype html>", "<title>Your account</title>", "<p>Welcome back, …</p>"];

const hex = (n: number, seed: string, f: number) =>
  Array.from({ length: n }, (_, i) => Math.floor(random(`${seed}-${i}-${Math.floor(f / 3)}`) * 16).toString(16)).join("");

export const S1Hook: React.FC = () => {
  const f = useCurrentFrame();
  const { beat } = beatsFor("s1_hook");
  const tr = traces.m0_github;
  const bEnc = beat("encrypted.");
  const bNo = beat("No");
  const bBut = beat("But");
  const bInside = beat("inside");
  const bNot = beat("not");
  const bIts = beat("its");
  const bShape = beat("shape.");
  const bGive = beat("give");
  const bAway = beat("away.");

  // payload panel: plain → ciphertext, then leaves
  const panelOut = ramp(f, bBut + 4, bInside + 8, EIO);
  // trace strip: dim under the panel, then centre stage
  const rise = ramp(f, bBut, bNot, EIO);
  const stripY = interpolate(rise, [0, 1], [540, 330]);
  const stripOpacity = interpolate(rise, [0, 1], [0.32, 1]);
  const reveal = interpolate(f, [4, bEnc + 30], [0, 1], { ...CLAMP, easing: EIO });
  const outline = ramp(f, bShape, bShape + 26, EIO);
  const tag = enter(f, bGive - 4, { dx: 40, dy: 0, dur: 14 });
  const stamp = pop(f, bAway, 12);

  return (
    <AbsoluteFill>
      {/* payload */}
      <div style={{ position: "absolute", left: 460, top: 118, width: 1000, opacity: 1 - panelOut, translate: `0px ${-panelOut * 60}px`, ...(f < 6 ? { opacity: f / 6 } : {}) }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 14 }}>
          <span style={{ fontFamily: F.mono, fontSize: 19, letterSpacing: "0.16em", color: C.mute }}>WHAT YOUR BROWSER SENDS AND GETS</span>
          <span style={{ display: "flex", alignItems: "center", gap: 10, ...pop(f, bEnc, 14) }}>
            <LockIcon size={34} color={C.ok} />
            <span style={{ fontFamily: F.mono, fontSize: 20, letterSpacing: "0.12em", color: C.ok }}>ENCRYPTED · TLS</span>
          </span>
        </div>
        <div style={{ background: "rgba(10,15,27,0.85)", border: `1px solid ${C.rule}`, borderRadius: 6, padding: "22px 28px" }}>
          {PLAIN.map((line, i) => {
            const flip = ramp(f, bEnc - 2 + i * 2, bEnc + 6 + i * 2);
            const cipher = hex(Math.max(18, line.length + 6), `l${i}`, f);
            return (
              <div key={i} style={{ fontFamily: F.mono, fontSize: 28, lineHeight: 1.55, color: flip > 0.5 ? C.dim : C.chalk, whiteSpace: "nowrap", overflow: "hidden" }}>
                {flip > 0.5 ? cipher : line}
              </div>
            );
          })}
        </div>
        <div style={{ marginTop: 16, fontFamily: F.ui, fontSize: 26, color: C.mute, ...enter(f, bNo, { dur: 12 }) }}>
          Anyone in between sees only <span style={{ color: C.chalk }}>ciphertext</span>.
        </div>
      </div>

      {/* the shape */}
      <div style={{ position: "absolute", left: 160, top: stripY, width: 1600 }}>
        <div style={{ position: "absolute", left: 0, top: -150, width: 1600, textAlign: "center", fontFamily: F.display, fontWeight: 700, fontSize: 150, letterSpacing: "0.02em", lineHeight: 1, color: C.chalk }}>
          <span style={{ display: "inline-block", ...pop(f, bNot, 10) }}>NOT&nbsp;</span>
          <span style={{ display: "inline-block", ...pop(f, bIts, 10) }}>ITS&nbsp;</span>
          <span style={{ display: "inline-block", color: C.amber, ...pop(f, bShape, 12) }}>SHAPE.</span>
        </div>
        <div style={{ position: "absolute", left: 0, top: -34, fontFamily: F.mono, fontSize: 18, letterSpacing: "0.14em", color: C.amber, opacity: rise }}>▲ OUT · TO THE WEBSITE</div>
        <div style={{ position: "absolute", left: 0, top: 432, fontFamily: F.mono, fontSize: 18, letterSpacing: "0.14em", color: C.azure, opacity: rise }}>▼ IN · FROM THE WEBSITE</div>
        <TraceBars packets={tr.packets} tMax={3.8} bins={200} width={1600} height={420} reveal={reveal} outline={outline} opacity={stripOpacity} />
        <div style={{ position: "absolute", right: 0, top: 438, display: "flex", alignItems: "center", gap: 16, ...tag }}>
          <div style={{ fontFamily: F.mono, fontSize: 20, letterSpacing: "0.12em", color: C.alert }}>SHAPE ALONE →</div>
          <div style={{ fontFamily: F.display, fontWeight: 700, fontSize: 64, color: C.ink, background: C.alert, padding: "2px 20px", borderRadius: 4, ...stamp }}>
            {scramble("GITHUB", f, bAway - 2, bAway + 10, "gh")}
          </div>
        </div>
      </div>
    </AbsoluteFill>
  );
};
