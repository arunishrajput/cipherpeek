import React from "react";
import { AbsoluteFill, Img, interpolate, staticFile, useCurrentFrame } from "remotion";
import { Cursor } from "../components/icons";
import { Kicker, Panel, Source } from "../components/ui";
import { countUp, enter, ramp } from "../lib/anim";
import { beatsFor } from "../lib/beats";
import { num } from "../lib/data";
import { C, EIO, F } from "../lib/theme";

// Panel boxes in the 1920×1080 rehearsal screenshot (docs/screenshots/p11-kiosk-act1-1-github).
const BOX = {
  pick: [1276, 585, 630, 312],
  packets: [14, 178, 1892, 392],
  sees: [14, 585, 540, 480],
  guess: [570, 585, 690, 480],
  github: [1595, 690, 142, 52],
} as const;

export const S8Live: React.FC = () => {
  const f = useCurrentFrame();
  const { beat } = beatsFor("s8_live");
  const bLive = beat("live.");
  const bJudge = beat("judge");
  const bSite = beat("site,");
  const bDash = beat("dashboard");
  const bObs = beat("observer");
  const bEarly = beat("early");
  const bEvery = beat("Every");
  const bMeas = beat("measurement,");
  const bClean = beat("clean");
  const b24 = beat("24");

  // the screenshot: big first, then it steps aside for the numbers
  const aside = ramp(f, bEvery - 8, bEvery + 14, EIO);
  const S = interpolate(aside, [0, 1], [0.72, 0.43]);
  const X = interpolate(aside, [0, 1], [(1920 - 1920 * 0.72) / 2, 160]);
  const Y = interpolate(aside, [0, 1], [158, 300]);
  const tilt = interpolate(ramp(f, 0, 22), [0, 1], [14, 0]);

  const callout = (box: readonly number[], text: string, from: number, to: number, color: string = C.amber) => {
    const o = ramp(f, from, from + 8) * (1 - ramp(f, to, to + 8));
    if (o <= 0) return null;
    const [x, y, w, h] = box;
    return (
      <div key={text} style={{ position: "absolute", left: X + x * S, top: Y + y * S, width: w * S, height: h * S, border: `3px solid ${color}`, borderRadius: 6, boxShadow: `0 0 0 2000px rgba(5,8,15,${0.5 * o}), 0 0 30px ${color}`, opacity: o }}>
        <div style={{ position: "absolute", left: -3, top: -40, padding: "4px 12px", background: color, color: C.ink, fontFamily: F.mono, fontSize: 18, letterSpacing: "0.1em", fontWeight: 700, whiteSpace: "nowrap", borderRadius: 3 }}>{text}</div>
      </div>
    );
  };

  // cursor travels to the "github" button and clicks
  const [gx, gy, gw, gh] = BOX.github;
  const cp = ramp(f, bJudge - 4, bSite - 4, EIO);
  const cx = interpolate(cp, [0, 1], [X + 1500 * S, X + (gx + gw / 2) * S]);
  const cy = interpolate(cp, [0, 1], [Y + 1100 * S, Y + (gy + gh / 2) * S]);
  const cursorOn = ramp(f, bJudge - 6, bJudge) * (1 - ramp(f, bDash, bDash + 8));
  const ripple = ramp(f, bSite, bSite + 14);

  const stats: { kick: string; big: string; sub: string; k: string; at: number }[] = [
    { kick: "Live, end to end", big: `${num("live_final_correct")} of ${num("live_final_n")}`, sub: "final verdicts correct · one headed visit per site (small n: a count, not a rate)", k: "live_final_correct", at: bMeas - 8 },
    { kick: "Verdict latency", big: `${num("live_final_p50_ms").toFixed(1)} ms`, sub: "median · page load cut → prediction on screen", k: "live_final_p50_ms", at: bMeas + 2 },
    { kick: "Clean-room rebuild", big: `${Math.round(countUp(f, b24 - 10, b24 + 4, 0, num("cr_matched")))} / ${num("cr_compared")}`, sub: `result files reproduced exactly · ${num("cr_figures_identical")} / ${num("cr_figures_compared")} figures identical`, k: "cr_matched", at: bClean - 6 },
  ];

  return (
    <AbsoluteFill>
      <Kicker style={{ position: "absolute", left: 160, top: 118, ...enter(f, Math.min(4, bLive - 30), { out: bEvery - 10 }) }}>The live dashboard · a rehearsal run</Kicker>
      <div style={{ position: "absolute", left: X, top: Y, width: 1920 * S, height: 1080 * S, perspective: 1400 }}>
        <div style={{ width: "100%", height: "100%", rotate: `x ${tilt}deg`, borderRadius: 8, overflow: "hidden", border: `1px solid ${C.rule}`, boxShadow: "0 30px 90px rgba(0,0,0,0.6)", ...enter(f, 0, { dur: 20, dy: 40 }) }}>
          <Img src={staticFile("shots/p11-kiosk-act1-1-github-1920x1080.png")} style={{ width: "100%", height: "100%" }} />
        </div>
      </div>
      <div style={{ position: "absolute", left: X, top: Y + 1080 * S + 12, fontFamily: F.mono, fontSize: 15, color: C.dim, opacity: aside }}>docs/screenshots/p11-kiosk-act1-1-github · Mode 0, verdict github ✓</div>

      {callout(BOX.pick, "1 · A JUDGE PICKS A SITE", bJudge - 4, bDash - 4)}
      {callout(BOX.packets, "2 · ENCRYPTED PACKETS, AS THEY HAPPEN", bDash - 2, bObs - 2, C.azure)}
      {callout(BOX.sees, "3 · ALL THE OBSERVER GETS", bObs - 2, bEarly - 4, C.azure)}
      {callout(BOX.guess, "4 · EARLY GUESS → FINAL VERDICT", bEarly - 4, bEvery - 8, C.alert)}

      {cursorOn > 0 && (
        <div style={{ position: "absolute", left: cx - 4, top: cy - 4, opacity: cursorOn }}>
          {ripple > 0 && ripple < 1 && <div style={{ position: "absolute", left: 4 - 30 * ripple, top: 4 - 30 * ripple, width: 60 * ripple, height: 60 * ripple, borderRadius: "50%", border: `3px solid ${C.amber}`, opacity: 1 - ripple }} />}
          <Cursor size={42} style={{ scale: f >= bSite && f < bSite + 4 ? "0.88" : "1" }} />
        </div>
      )}

      {/* the numbers */}
      <div style={{ position: "absolute", left: 1050, top: 232, width: 710 }}>
        {stats.map((s) => (
          <Panel key={s.kick} style={{ padding: "16px 22px", marginBottom: 18, ...enter(f, s.at, { dx: 40, dy: 0 }) }} accent={s.k === "cr_matched" ? C.ok : C.amber}>
            <Kicker color={s.k === "cr_matched" ? C.ok : C.amber}>{s.kick}</Kicker>
            <div style={{ display: "flex", alignItems: "baseline", gap: 18, marginTop: 4 }}>
              <span style={{ fontFamily: F.display, fontWeight: 700, fontSize: 70, color: C.chalk, lineHeight: 1, whiteSpace: "nowrap" }}>{s.big}</span>
              <span style={{ fontFamily: F.ui, fontSize: 18, color: C.mute, lineHeight: 1.3 }}>{s.sub}</span>
            </div>
            <Source k={s.k} style={{ marginTop: 8 }} />
          </Panel>
        ))}
        <div style={{ fontFamily: F.mono, fontSize: 20, color: C.ok, padding: "10px 16px", background: C.ink2, border: `1px solid ${C.rule}`, borderRadius: 4, ...enter(f, bClean, { dy: 10 }) }}>
          $ make eval <span style={{ color: C.dim }}>  # regenerates every offline result</span>
        </div>
      </div>
    </AbsoluteFill>
  );
};
