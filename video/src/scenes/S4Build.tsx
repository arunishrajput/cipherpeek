import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { CheckIcon, EyeIcon, GlobeIcon, LaptopIcon, LockIcon, ServerIcon, TreeIcon } from "../components/icons";
import { Kicker, Panel } from "../components/ui";
import { enter, pop, ramp, scramble } from "../lib/anim";
import { beatsFor } from "../lib/beats";
import { list, num, traces } from "../lib/data";
import { C, CLAMP, EIO, F } from "../lib/theme";

const GROUP_NAMES: Record<string, string> = {
  counts: "counts",
  bytes: "bytes",
  sizes: "sizes",
  bursts: "bursts",
  timing: "timing",
  cumul: "cumulative curve",
  early: "early packets",
  ordering: "ordering",
};

const HIDDEN: [string, string][] = [
  ["Website IP address", "addresses,"],
  ["DNS lookup", "DNS,"],
  ["Server name (TLS SNI)", "DNS,"],
  ["URL & HTTP headers", "content,"],
  ["Page content", "content,"],
];

const Node: React.FC<{ x: number; icon: React.ReactNode; title: string; sub: string; style?: React.CSSProperties }> = ({ x, icon, title, sub, style }) => (
  <div style={{ position: "absolute", left: x - 130, top: 222, width: 260, textAlign: "center", ...style }}>
    <div style={{ width: 104, height: 104, margin: "0 auto", borderRadius: 14, background: C.slate, border: `1.5px solid ${C.rule}`, display: "flex", alignItems: "center", justifyContent: "center" }}>{icon}</div>
    <div style={{ marginTop: 14, fontFamily: F.mono, fontSize: 20, letterSpacing: "0.12em", color: C.chalk }}>{title}</div>
    <div style={{ marginTop: 4, fontFamily: F.ui, fontSize: 18, color: C.mute }}>{sub}</div>
  </div>
);

export const S4Build: React.FC = () => {
  const f = useCurrentFrame();
  const { beat } = beatsFor("s4_build");
  const g = traces.m0_github;
  const bEnc = beat("encrypted");
  const bVpn = beat("VPN,");
  const bUser = beat("user");
  const bExit = beat("exit.");
  const bLink = beat("link");
  const bObs = beat("observer.");
  const bThree = beat("three");
  const bNumbers = beat("numbers");
  const bTime = beat("time,");
  const bDir = beat("direction,");
  const bSize = beat("size.");
  const bTests = beat("tests");
  const bFrom = beat("From");
  const bThree2 = beat("three", 2);
  const bMl = beat("machine-learning");
  const bNames = beat("names");
  const bSite = beat("website.");

  // phase 2: the architecture moves up, panels appear below
  const up = ramp(f, bThree - 8, bThree + 14, EIO);
  const pipe = ramp(f, bEnc - 4, bEnc + 22, EIO);
  const tap = ramp(f, bLink, bObs + 4, EIO);
  const hiddenOut = ramp(f, bFrom - 6, bFrom + 8);
  const colHi = (b: number, e: number) => ramp(f, b - 2, b + 4) * (1 - ramp(f, e - 2, e + 4));

  const ticks = Array.from({ length: 12 }, (_, i) => i);

  return (
    <AbsoluteFill>
      <Kicker style={{ position: "absolute", left: 160, top: 120, ...enter(f, 4, { out: bThree - 10 }) }}>What we built</Kicker>

      {/* architecture */}
      <div style={{ position: "absolute", left: 0, top: 120, width: 1920, height: 520, transformOrigin: "960px 0px", scale: String(interpolate(up, [0, 1], [1, 0.64])), translate: `0px ${interpolate(up, [0, 1], [40, -56])}px` }}>
        <Node x={330} icon={<LaptopIcon size={64} />} title="YOUR LAPTOP" sub="browser + tunnel client" style={enter(f, bUser - 8)} />
        <Node x={1430} icon={<ServerIcon size={64} />} title="TUNNEL EXIT" sub="decrypts, strips padding" style={enter(f, bExit - 6)} />
        <Node x={1700} icon={<GlobeIcon size={60} />} title="WEBSITES" sub="the real sites" style={enter(f, bExit + 2)} />
        <svg width={1920} height={520} style={{ position: "absolute", left: 0, top: 0, overflow: "visible" }}>
          <defs>
            <linearGradient id="pipeG" x1="0" x2="1">
              <stop offset="0" stopColor={C.amber} />
              <stop offset="1" stopColor={C.azure} />
            </linearGradient>
            <clipPath id="pipeClip">
              <rect x={470} y={244} width={820 * pipe} height={60} rx={30} />
            </clipPath>
          </defs>
          <line x1={1560} x2={1640} y1={274} y2={274} stroke={C.mute} strokeWidth={2} strokeDasharray="6 6" opacity={ramp(f, bExit, bExit + 10)} />
          <line x1={382} x2={470} y1={274} y2={274} stroke={C.amber} strokeWidth={3} opacity={ramp(f, bUser - 4, bUser + 6)} />
          <line x1={1290} x2={1378} y1={274} y2={274} stroke={C.azure} strokeWidth={3} opacity={ramp(f, bExit - 4, bExit + 6)} />
          <rect x={470} y={244} width={820 * pipe} height={60} rx={30} fill="rgba(10,15,27,0.95)" stroke="url(#pipeG)" strokeWidth={3} />
          <g clipPath="url(#pipeClip)">
            {ticks.map((i) => {
              const xo = 480 + ((i * 70 + f * 5) % 810);
              const xi = 1280 - ((i * 70 + 35 + f * 5) % 810);
              return (
                <g key={i}>
                  <rect x={xo} y={254} width={5} height={16} fill={C.amber} opacity={0.9} />
                  <rect x={xi} y={278} width={5} height={16} fill={C.azure} opacity={0.9} />
                </g>
              );
            })}
          </g>
          {/* observer tap */}
          <line x1={880} x2={880} y1={160} y2={160 + 84 * tap} stroke={C.alert} strokeWidth={2.5} strokeDasharray="7 6" />
          {tap > 0.95 && <circle cx={880} cy={244} r={6} fill={C.alert} />}
        </svg>
        <div style={{ position: "absolute", left: 470, top: 318, width: 820, textAlign: "center", fontFamily: F.mono, fontSize: 19, letterSpacing: "0.12em", color: C.mute, ...enter(f, bVpn - 4) }}>
          ONE ENCRYPTED TUNNEL · LIKE A VPN
        </div>
        <div style={{ position: "absolute", left: 1065, top: 247, width: 54, height: 54, borderRadius: 27, background: C.ink, border: `2px solid ${C.ok}`, display: "flex", alignItems: "center", justifyContent: "center", ...pop(f, bEnc + 10, 12) }}>
          <LockIcon size={32} color={C.ok} />
        </div>
        {/* observer */}
        <div style={{ position: "absolute", left: 822, top: 44, display: "flex", alignItems: "center", gap: 20, ...pop(f, bObs - 6, 14) }}>
          <div style={{ width: 116, height: 116, borderRadius: 58, background: "rgba(255,107,90,0.12)", border: `2.5px solid ${C.alert}`, display: "flex", alignItems: "center", justifyContent: "center" }}>
            <EyeIcon size={66} color={C.alert} />
          </div>
          <div>
            <div style={{ fontFamily: F.mono, fontSize: 22, letterSpacing: "0.12em", color: C.alert }}>PASSIVE OBSERVER</div>
            <div style={{ marginTop: 4, fontFamily: F.ui, fontSize: 19, color: C.mute }}>watches only the tunnel link, like an ISP</div>
          </div>
        </div>
      </div>

      {/* what the observer sees */}
      <Panel style={{ position: "absolute", left: 160, top: 470, width: 640, height: 420, padding: "22px 26px", ...enter(f, bThree - 2, { dy: 40 }) }} accent={C.alert}>
        <Kicker color={C.alert}>What the observer sees</Kicker>
        <div style={{ display: "grid", gridTemplateColumns: "1.2fr 1.3fr 1fr", marginTop: 16, fontFamily: F.mono, fontSize: 19, letterSpacing: "0.12em" }}>
          {[
            ["TIME", bTime, bDir],
            ["DIRECTION", bDir, bSize],
            ["SIZE", bSize, bSize + 30],
          ].map(([t, b, e]) => {
            const hi = colHi(b as number, e as number);
            return (
              <div key={t as string} style={{ color: hi > 0.5 ? C.ink : C.mute, background: `rgba(255,176,0,${hi})`, padding: "4px 8px", borderRadius: 3, justifySelf: "start" }}>
                {t}
              </div>
            );
          })}
        </div>
        {g.packets.slice(0, 7).map(([t, d, len], i) => (
          <div key={i} style={{ display: "grid", gridTemplateColumns: "1.2fr 1.3fr 1fr", padding: "6px 8px", borderTop: `1px solid ${C.slate2}`, fontFamily: F.mono, fontSize: 22, ...enter(f, bNumbers + i * 4, { dur: 10, dy: 10, blur: 0 }) }}>
            <span style={{ color: C.chalk }}>+{t.toFixed(3)} s</span>
            <span style={{ color: d > 0 ? C.amber : C.azure }}>{d > 0 ? "▲ out" : "▼ in"}</span>
            <span style={{ color: C.chalk }}>{len} B</span>
          </div>
        ))}
      </Panel>

      {/* hidden from the observer */}
      <Panel style={{ position: "absolute", left: 860, top: 470, width: 900, height: 420, padding: "22px 30px", ...enter(f, beat("addresses,") - 8, { dy: 40, out: bFrom - 6 }) }} accent={C.ok}>
        <Kicker color={C.ok}>Hidden from the observer</Kicker>
        <div style={{ marginTop: 18, display: "grid", gridTemplateColumns: "1fr 1fr", rowGap: 18, columnGap: 30 }}>
          {HIDDEN.map(([name, word], i) => {
            const a = beat(word) + (i === 2 || i === 4 ? 6 : 0);
            const bar = ramp(f, a + 4, a + 18);
            return (
              <div key={name} style={{ ...enter(f, a, { dur: 10, dy: 10 }) }}>
                <div style={{ fontFamily: F.ui, fontSize: 23, color: C.dim, textDecoration: "line-through", textDecorationColor: C.alert }}>{name}</div>
                <div style={{ marginTop: 6, height: 14, width: `${bar * 100}%`, background: C.ink2, border: `1px solid ${C.rule}` }} />
              </div>
            );
          })}
        </div>
        <div style={{ position: "absolute", left: 30, right: 30, bottom: 26, display: "flex", alignItems: "center", gap: 14, padding: "12px 16px", background: C.ink2, borderRadius: 4, fontFamily: F.mono, fontSize: 20, ...enter(f, bTests - 4, { dur: 12, dy: 12 }) }}>
          <span style={{ color: C.dim, whiteSpace: "nowrap" }}>$ make test</span>
          <CheckIcon size={22} />
          <span style={{ color: C.ok }}>threat-model tests: forbidden fields can't reach the observer</span>
        </div>
      </Panel>

      {/* from three numbers to a name */}
      <div style={{ position: "absolute", left: 860, top: 470, width: 900, height: 420, opacity: hiddenOut }}>
        <svg width={900} height={420} style={{ position: "absolute", left: 0, top: 0 }}>
          {[
            [-50, 0, bThree2],
            [318, 368, bMl + 4],
            [578, 628, bNames - 2],
          ].map(([x1, x2, b], i) => {
            const p = ramp(f, b as number, (b as number) + 10);
            return (
              <g key={i} opacity={p}>
                <line x1={x1} x2={(x1 as number) + ((x2 as number) - (x1 as number)) * p} y1={210} y2={210} stroke={C.chalk} strokeWidth={3} />
                <path d={`M${(x2 as number) - 12} 200 L${x2} 210 L${(x2 as number) - 12} 220`} fill="none" stroke={C.chalk} strokeWidth={3} opacity={p > 0.9 ? 1 : 0} />
              </g>
            );
          })}
        </svg>
        <Panel style={{ position: "absolute", left: 0, top: 40, width: 310, height: 340, padding: "18px 18px", ...enter(f, bThree2 - 4, { dy: 20 }) }}>
          <div style={{ fontFamily: F.display, fontWeight: 700, fontSize: 64, color: C.chalk, lineHeight: 1 }}>{num("exp1_n_features")}</div>
          <Kicker style={{ marginTop: 4 }}>features</Kicker>
          <div style={{ marginTop: 14, display: "flex", flexWrap: "wrap", gap: 7 }}>
            {list<string[]>("exp1_feature_groups").map((gname, i) => (
              <span key={gname} style={{ fontFamily: F.mono, fontSize: 15, color: C.mute, border: `1px solid ${C.rule}`, borderRadius: 3, padding: "3px 7px", ...pop(f, bThree2 + 4 + i * 2, 8) }}>
                {GROUP_NAMES[gname] ?? gname}
              </span>
            ))}
          </div>
        </Panel>
        <Panel style={{ position: "absolute", left: 380, top: 90, width: 200, height: 240, padding: "20px 14px", textAlign: "center", ...pop(f, bMl, 14) }}>
          <TreeIcon size={84} color={C.amber} />
          <div style={{ marginTop: 10, fontFamily: F.mono, fontSize: 19, letterSpacing: "0.1em", color: C.chalk }}>RANDOM FOREST</div>
          <div style={{ marginTop: 4, fontFamily: F.ui, fontSize: 16, color: C.mute }}>also XGBoost</div>
        </Panel>
        <div style={{ position: "absolute", left: 640, top: 130, width: 260, ...pop(f, bNames, 12) }}>
          <Kicker color={C.alert}>The observer's guess</Kicker>
          <div style={{ marginTop: 6, fontFamily: F.display, fontWeight: 700, fontSize: 80, color: C.chalk, lineHeight: 1 }}>{scramble("GITHUB", f, bNames, bSite + 10, "v")}</div>
          <div style={{ marginTop: 8, fontFamily: F.mono, fontSize: 17, color: C.dim, opacity: interpolate(f, [bSite + 8, bSite + 16], [0, 1], CLAMP) }}>
            no decryption needed
          </div>
        </div>
      </div>
    </AbsoluteFill>
  );
};
