import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { TraceBars } from "../components/TraceBars";
import { CheckIcon, LockIcon } from "../components/icons";
import { Kicker } from "../components/ui";
import { enter, pop, ramp, scramble } from "../lib/anim";
import { beatsFor } from "../lib/beats";
import { MAX_LEN, thousands, traces } from "../lib/data";
import { C, CLAMP, EIO, F } from "../lib/theme";

// Eight real packets from the start of a github page load (data/traces.json → m0_github).
const ENV_IDX = [0, 1, 2, 3, 4, 6, 7, 8];
const STRIPS = ["m0_github", "m0_python", "m0_wikipedia"] as const;

const Envelope: React.FC<{ w: number; h: number; color: string; locked: number }> = ({ w, h, color, locked }) => (
  <svg width={w} height={h} style={{ overflow: "visible" }}>
    <rect x={1} y={1} width={w - 2} height={h - 2} rx={6} fill={C.slate2} stroke={color} strokeWidth={2.5} />
    <path d={`M3 4 L${w / 2} ${h * 0.56} L${w - 3} 4`} fill="none" stroke={color} strokeWidth={2} opacity={0.8} />
    <circle cx={w / 2} cy={h * 0.56} r={13} fill={C.ink} stroke={color} strokeWidth={2} />
    <g transform={`translate(${w / 2 - 10} ${h * 0.56 - 10})`} opacity={locked}>
      <LockIcon size={20} color={color} stroke={3} />
    </g>
  </svg>
);

export const S2Concept: React.FC = () => {
  const f = useCurrentFrame();
  const { beat } = beatsFor("s2_concept");
  const g = traces.m0_github;
  const bEnv = beat("envelopes.");
  const bLet = beat("letters,");
  const bCount = beat("count");
  const bBig = beat("big");
  const bWhen = beat("when");
  const bEvery = beat("Every");
  const bLoads = beat("loads");
  const bFp = beat("fingerprint.");
  const bWeb = beat("website", 2);

  const envOut = ramp(f, bEvery - 2, bEvery + 14, EIO);
  const dim = ramp(f, bWeb - 14, bWeb + 2);
  const scanX = interpolate(f, [bFp - 4, bFp + 26], [0, 1], { ...CLAMP, easing: EIO });

  return (
    <AbsoluteFill>
      {/* ── Phase A: sealed envelopes ─────────────────────────── */}
      <AbsoluteFill style={{ opacity: 1 - envOut, translate: `0px ${envOut * 80}px`, filter: `blur(${envOut * 6}px)` }}>
        <Kicker style={{ position: "absolute", left: 160, top: 150, ...enter(f, bEnv - 6) }}>Packets are like sealed envelopes</Kicker>
        <div style={{ position: "absolute", right: 160, top: 136, display: "flex", gap: 18 }}>
          {[
            ["Count", bCount],
            ["Size", bBig],
            ["Timing", bWhen],
          ].map(([t, b]) => (
            <div key={t as string} style={{ display: "flex", alignItems: "center", gap: 8, padding: "6px 14px", border: `1.5px solid ${C.ok}`, borderRadius: 4, fontFamily: F.mono, fontSize: 20, letterSpacing: "0.1em", color: C.ok, ...pop(f, b as number, 12) }}>
              <CheckIcon size={20} stroke={4} /> {(t as string).toUpperCase()}
            </div>
          ))}
          <div style={{ display: "flex", alignItems: "center", gap: 8, padding: "6px 14px", border: `1.5px solid ${C.alert}`, borderRadius: 4, fontFamily: F.mono, fontSize: 20, letterSpacing: "0.1em", color: C.alert, textDecoration: "line-through", ...pop(f, bLet, 12) }}>
            CONTENT
          </div>
        </div>
        {ENV_IDX.map((pi, i) => {
          const [t, d, len] = g.packets[pi];
          const color = d > 0 ? C.amber : C.azure;
          const w = 160;
          const h = 80 + 200 * (len / MAX_LEN);
          const x = 200 + i * 200;
          const base = 700;
          const inP = ramp(f, bEnv - 10 + i * 3, bEnv + 8 + i * 3);
          return (
            <div key={pi} style={{ position: "absolute", left: x, top: base - h, opacity: inP, translate: `${(1 - inP) * -260}px 0px` }}>
              <div style={{ position: "absolute", left: 0, width: w, top: -44, textAlign: "center", fontFamily: F.mono, fontSize: 22, color, ...pop(f, bCount + i * 3, 10) }}>
                {d > 0 ? "▲" : "▼"} #{i + 1}
              </div>
              <Envelope w={w} h={h} color={color} locked={ramp(f, bLet + i * 2, bLet + 8 + i * 2)} />
              <div style={{ position: "absolute", left: 0, width: w, top: h + 14, textAlign: "center", fontFamily: F.mono, fontSize: 24, color: C.chalk, ...enter(f, bBig + i * 2, { dur: 10, dy: 10 }) }}>
                {len} B
              </div>
              <div style={{ position: "absolute", left: 0, width: w, top: h + 48, textAlign: "center", fontFamily: F.mono, fontSize: 19, color: C.mute, ...enter(f, bWhen + i * 2, { dur: 10, dy: 10 }) }}>
                +{t.toFixed(3)} s
              </div>
            </div>
          );
        })}
        <div style={{ position: "absolute", left: 160, top: 850, fontFamily: F.mono, fontSize: 17, color: C.dim, ...enter(f, bWhen + 18) }}>
          ▲ out to the website · ▼ in from the website — the first packets of a real page load from our dataset
        </div>
      </AbsoluteFill>

      {/* ── Phase B/C: every site has its own rhythm ──────────── */}
      <AbsoluteFill style={{ opacity: f < bEvery - 2 ? 0 : 1 }}>
        {STRIPS.map((key, i) => {
          const tr = traces[key];
          const y = 205 + i * 200;
          const inP = ramp(f, bEvery + 4 + i * 6, bEvery + 18 + i * 6);
          const reveal = interpolate(f, [bLoads + i * 8, bLoads + i * 8 + 44], [0, 1], CLAMP);
          return (
            <div key={key} style={{ position: "absolute", left: 160, top: y, width: 1600, height: 170, opacity: inP * (1 - dim * 0.82), filter: `blur(${dim * 3}px)` }}>
              <div style={{ position: "absolute", left: 0, top: 44, width: 230 }}>
                <div style={{ fontFamily: F.display, fontWeight: 700, fontSize: 54, color: C.chalk, lineHeight: 1 }}>{tr.site}</div>
                <div style={{ marginTop: 8, fontFamily: F.mono, fontSize: 17, color: C.mute }}>
                  {thousands(tr.n_packets)} packets · {tr.duration_s.toFixed(1)} s
                </div>
              </div>
              <div style={{ position: "absolute", left: 260, top: 0 }}>
                <TraceBars packets={tr.packets} tMax={3.8} bins={190} width={1340} height={170} reveal={reveal} outline={ramp(f, bFp + i * 4, bFp + 24 + i * 4, EIO)} />
              </div>
            </div>
          );
        })}
        {f >= bFp - 4 && f <= bFp + 28 && (
          <div style={{ position: "absolute", top: 190, height: 620, left: 420 + scanX * 1340, width: 3, background: C.amber, boxShadow: `0 0 26px 6px rgba(255,176,0,0.5)` }} />
        )}
        <div style={{ position: "absolute", left: 160, top: 812, fontFamily: F.mono, fontSize: 17, color: C.dim, opacity: (1 - dim) * ramp(f, bLoads + 30, bLoads + 44) }}>
          Real page loads from our dataset, same time scale · bar height = packet size
        </div>
      </AbsoluteFill>

      {/* ── Title ───────────────────────────────────────────── */}
      <AbsoluteFill style={{ alignItems: "center", justifyContent: "center", opacity: dim, paddingBottom: 60 }}>
        <div style={{ fontFamily: F.display, fontWeight: 700, fontSize: 146, letterSpacing: "0.02em", lineHeight: 1, color: C.chalk, whiteSpace: "nowrap" }}>
          {scramble("WEBSITE", f, bWeb - 12, bWeb + 4, "w1")} <span style={{ color: C.amber }}>{scramble("FINGERPRINTING", f, bWeb, bWeb + 20, "w2")}</span>
        </div>
        <div style={{ marginTop: 20, fontFamily: F.ui, fontSize: 32, color: C.mute, ...enter(f, bWeb + 12) }}>naming a website from the shape of its encrypted traffic</div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
