import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { LogoMark } from "../components/Logo";
import { Kicker, Pill } from "../components/ui";
import { enter, pop, ramp } from "../lib/anim";
import { beatsFor } from "../lib/beats";
import { C, CLAMP, EIO, F } from "../lib/theme";

// Citations as recorded in docs/RESEARCH.md (authors, venue, year).
type Paper = { title: string; who: string; venue: string; year: number; at: string; delay?: number; note?: string };
const ATTACKS: (Paper & { cx: number })[] = [
  { title: "k-fingerprinting", who: "Hayes & Danezis", venue: "USENIX Security", year: 2016, at: "k-fingerprinting", cx: 640 },
  { title: "CUMUL", who: "Panchenko et al.", venue: "NDSS", year: 2016, at: "k-fingerprinting", delay: 8, cx: 885 },
  { title: "Deep Fingerprinting", who: "Sirinam et al.", venue: "ACM CCS", year: 2018, at: "Deep", cx: 1130 },
];
const DEFENSES: Paper[] = [
  { title: "Traffic Morphing", who: "Wright, Coull & Monrose", venue: "NDSS", year: 2009, at: "followed:" },
  { title: "Tamaraw", who: "Cai et al.", venue: "ACM CCS", year: 2014, at: "padding," },
  { title: "WTF-PAD", who: "Juarez et al.", venue: "ESORICS", year: 2016, at: "cover" },
  { title: "Walkie-Talkie", who: "Wang & Goldberg", venue: "USENIX Security", year: 2017, at: "traffic," },
  { title: "Maybenot", who: "Pulls & Witwer", venue: "WPES", year: 2023, at: "Maybenot,", note: "used in Mullvad VPN (DAITA)" },
  { title: "Chameleon", who: "Cui et al.", venue: "arXiv preprint", year: 2026, at: "morphing." },
  { title: "Lightening the Load", who: "Khajavi & Wang", venue: "NDSS", year: 2026, at: "morphing.", delay: 8 },
];

const AX_Y = 545;
const X0 = 150;
const X1 = 1770;
const yearX = (y: number) => X0 + ((y - 2009) / 17) * (X1 - X0);

const Card: React.FC<{ p: Paper; color: string; f: number; at: number; glow?: number; width?: number }> = ({ p, color, f, at, glow = 0, width = 214 }) => (
  <div
    style={{
      width,
      padding: "12px 14px 13px",
      background: "rgba(24,34,53,0.92)",
      border: `1px solid ${glow > 0 ? color : C.rule}`,
      borderTop: `3px solid ${color}`,
      borderRadius: 6,
      boxShadow: glow > 0 ? `0 0 ${28 * glow}px rgba(255,176,0,${0.45 * glow})` : "0 12px 30px rgba(0,0,0,0.35)",
      ...pop(f, at, 13),
    }}
  >
    <div style={{ fontFamily: F.ui, fontWeight: 700, fontSize: 21, color: C.chalk, lineHeight: 1.15 }}>{p.title}</div>
    <div style={{ marginTop: 7, fontFamily: F.mono, fontSize: 14.5, color: C.mute, lineHeight: 1.35 }}>{p.who}</div>
    <div style={{ fontFamily: F.mono, fontSize: 14.5, color: C.dim, lineHeight: 1.35 }}>
      {p.venue} · {p.year}
    </div>
  </div>
);

export const S3Research: React.FC = () => {
  const f = useCurrentFrame();
  const { beat } = beatsFor("s3_research");
  const draw = interpolate(f, [2, beat("decade,") + 26], [0, 1], { ...CLAMP, easing: EIO });
  const bMl = beat("machine");
  const bMay = beat("Maybenot,");
  const bMull = beat("Mullvad");
  const bCp = beat("CipherPeek");
  const bLive = beat("live.");
  const attackGlow = ramp(f, bMl, bMl + 10) * (1 - ramp(f, beat("Defenses"), beat("Defenses") + 12));
  const at = (p: Paper) => beat(p.at) + (p.delay ?? 0);

  return (
    <AbsoluteFill>
      <Kicker color={C.alert} style={{ position: "absolute", left: 150, top: 300, ...enter(f, beat("research")) }}>
        ▲ Attacks
      </Kicker>
      <Kicker color={C.ok} style={{ position: "absolute", left: 150, top: 800, ...enter(f, beat("Defenses")) }}>
        ▼ Defenses
      </Kicker>

      {/* axis */}
      <svg width={1920} height={1080} style={{ position: "absolute", left: 0, top: 0 }}>
        <line x1={X0} x2={X0 + (X1 - X0) * draw} y1={AX_Y} y2={AX_Y} stroke={C.mute} strokeWidth={2} />
        {[2010, 2015, 2020, 2025].map((y) => (
          <g key={y} opacity={ramp(f, 2 + ((y - 2009) / 17) * 40, 12 + ((y - 2009) / 17) * 40)}>
            <line x1={yearX(y)} x2={yearX(y)} y1={AX_Y - 6} y2={AX_Y + 6} stroke={C.mute} strokeWidth={2} />
            <text x={yearX(y)} y={AX_Y + 34} fill={C.mute} fontFamily={F.mono} fontSize={19} textAnchor="middle">
              {y}
            </text>
          </g>
        ))}
        {ATTACKS.map((p) => {
          const a = at(p);
          return (
            <g key={p.title} opacity={ramp(f, a, a + 10)}>
              <line x1={p.cx} y1={478} x2={yearX(p.year)} y2={AX_Y} stroke={C.alert} strokeWidth={1.5} strokeDasharray="4 4" />
              <circle cx={yearX(p.year)} cy={AX_Y} r={6} fill={C.alert} />
            </g>
          );
        })}
        {DEFENSES.map((p, i) => {
          const a = at(p);
          const cx = 267 + i * 231;
          return (
            <g key={p.title} opacity={ramp(f, a, a + 10)}>
              <line x1={cx} y1={622} x2={yearX(p.year)} y2={AX_Y} stroke={C.ok} strokeWidth={1.5} strokeDasharray="4 4" />
              <circle cx={yearX(p.year)} cy={AX_Y} r={6} fill={C.ok} />
            </g>
          );
        })}
      </svg>

      {ATTACKS.map((p) => (
        <div key={p.title} style={{ position: "absolute", left: p.cx - 107, top: 368 }}>
          <Card p={p} color={C.alert} f={f} at={at(p)} glow={attackGlow * 0.6} />
        </div>
      ))}
      {DEFENSES.map((p, i) => {
        const g = p.note ? ramp(f, bMay, bMay + 10) * (1 - ramp(f, bCp, bCp + 12)) : 0;
        return (
          <div key={p.title} style={{ position: "absolute", left: 267 + i * 231 - 107, top: 622 }}>
            <Card p={p} color={C.ok} f={f} at={at(p)} glow={g} />
            {p.note && (
              <div style={{ marginTop: 10, ...enter(f, bMull - 4, { dur: 12, dy: 12 }) }}>
                <Pill color={C.amber} size={14}>
                  {p.note}
                </Pill>
              </div>
            )}
          </div>
        );
      })}

      {/* CipherPeek joins the timeline */}
      <div style={{ position: "absolute", left: 1400, top: 330, width: 340, padding: "16px 20px", background: "rgba(24,34,53,0.95)", border: `1.5px solid ${C.amber}`, borderRadius: 6, boxShadow: `0 0 40px rgba(255,176,0,0.35)`, ...pop(f, bCp, 14) }}>
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <LogoMark size={34} />
          <span style={{ fontFamily: F.display, fontWeight: 700, fontSize: 40, letterSpacing: "0.06em", color: C.chalk }}>CIPHERPEEK</span>
        </div>
        <div style={{ marginTop: 8, fontFamily: F.ui, fontSize: 19, color: C.mute }}>the attack and the defenses, on one live system</div>
        <div style={{ marginTop: 12, display: "flex", gap: 10 }}>
          <Pill color={C.alert} size={14}>
            attack
          </Pill>
          <Pill color={C.ok} size={14}>
            defenses
          </Pill>
          <span style={{ ...pop(f, bLive, 10) }}>
            <Pill color={C.amber} fill size={14}>
              ● live
            </Pill>
          </span>
        </div>
      </div>

      <div style={{ position: "absolute", right: 150, top: 880, fontFamily: F.mono, fontSize: 16, color: C.dim, ...enter(f, beat("followed:")) }}>
        Citations as recorded in docs/RESEARCH.md · BibTeX in docs/references.bib
      </div>
    </AbsoluteFill>
  );
};
