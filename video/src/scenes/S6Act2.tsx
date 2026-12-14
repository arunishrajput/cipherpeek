import React from "react";
import { AbsoluteFill, interpolate, random, useCurrentFrame } from "remotion";
import { ActHeader, Kicker, ModeSwitch, Panel, Pill, Source } from "../components/ui";
import { countUp, enter, fade, pop, ramp } from "../lib/anim";
import { beatsFor } from "../lib/beats";
import { MAX_LEN, list, num, pct, signedPct, thousands, traces } from "../lib/data";
import { C, CLAMP, EIO, F } from "../lib/theme";

const N = 48; // first packets of a real github load (Mode 0)

export const S6Act2: React.FC = () => {
  const f = useCurrentFrame();
  const { beat } = beatsFor("s6_act2");
  const pkts = traces.m0_github.packets.slice(0, N);
  const buckets = list<number[]>("m1_bucket_packet_lengths"); // on-the-wire sizes of the 512/1024/1426 B buckets
  const bucketOf = (len: number) => buckets.find((b) => b >= len) ?? buckets[buckets.length - 1];

  const bSwitch = beat("switched");
  const bPads = beat("pads");
  const bSizes = beat("sizes,");
  const bDummy = beat("dummy");
  const bOrig = beat("original");
  const b53 = beat("53");
  const bRetrained = beat("Retrained");
  const b99 = beat("99");
  const bPadding = beat("Padding");
  const b48 = beat("48");
  const bMoved = beat("moved");

  const zs = num("exp2_rf_zero_shot");
  const aw = num("exp2_rf_aware");
  const chance = num("chance_top1");
  const toLeft = ramp(f, bPadding - 4, bPadding + 12, EIO);

  // accuracy bars
  const barB = f < b53 ? 1 : countUp(f, b53, b53 + 18, 1, zs);
  const barC = countUp(f, bRetrained + 6, b99 + 6, 0, aw);
  const bars: [string, number, string, number][] = [
    ["No defense", num("exp1_rf_top1"), C.dim, 4],
    ["Padding vs the original model", barB, C.alert, bOrig - 4],
    ["Padding vs a retrained model", barC, C.alert, bRetrained - 4],
  ];

  const imp0 = list<Record<string, number>>("exp2_imp_rf_m0");
  const imp1 = list<Record<string, number>>("exp2_imp_rf_m1");
  const shift = ramp(f, bMoved - 6, bMoved + 18, EIO);

  // packet panel geometry
  const PW = 780;
  const PH = 380;
  const mid = PH / 2;
  const half = mid - 14;
  const step = PW / N;

  return (
    <AbsoluteFill>
      <ActHeader act="ACT 2" mode="Naive padding · Mode 1" color={C.amber} style={enter(f, 2)}>
        <div style={{ marginLeft: 10, ...enter(f, bSwitch - 10) }}>
          <ModeSwitch from="MODE 0" to="MODE 1" p={ramp(f, bSwitch, bSwitch + 10)} color={C.amber} />
        </div>
      </ActHeader>

      {/* left: packet sizes snap to buckets */}
      <Panel style={{ position: "absolute", left: 160, top: 230, width: 820, height: 560, padding: "20px 20px", ...fade(enter(f, bPads - 14, { dy: 30 }), 1 - toLeft) }}>
        <Kicker>Packet sizes on the wire · first {N} packets of a page load</Kicker>
        <svg width={PW} height={PH} style={{ marginTop: 26, overflow: "visible" }}>
          <line x1={0} x2={PW} y1={mid} y2={mid} stroke={C.rule} />
          {buckets.map((b) => {
            const o = ramp(f, bPads - 4, bPads + 8);
            const h = (b / MAX_LEN) * half;
            return (
              <g key={b} opacity={o}>
                <line x1={0} x2={PW} y1={mid - h} y2={mid - h} stroke={C.mute} strokeDasharray="5 6" opacity={0.6} />
                <line x1={0} x2={PW} y1={mid + h} y2={mid + h} stroke={C.mute} strokeDasharray="5 6" opacity={0.6} />
                <text x={PW + 10} y={mid - h + 6} fill={C.mute} fontFamily={F.mono} fontSize={15}>
                  {b} B
                </text>
              </g>
            );
          })}
          {pkts.map(([, d, len], i) => {
            const p = ramp(f, bPads + i * 0.8, bPads + 12 + i * 0.8, EIO);
            const L = len + (bucketOf(len) - len) * p;
            const h = (L / MAX_LEN) * half;
            const x = i * step + 2;
            return <rect key={i} x={x} y={d > 0 ? mid - h : mid + 1} width={step * 0.55} height={h} fill={d > 0 ? C.amber : C.azure} />;
          })}
          {pkts.map((_, i) => {
            if (i % 4 !== 2) return null;
            const r = random(`dummy-${i}`);
            const len = buckets[Math.floor(r * buckets.length)];
            const up = random(`dir-${i}`) > 0.5;
            const h = (len / MAX_LEN) * half;
            const o = ramp(f, bDummy + i * 0.6, bDummy + 8 + i * 0.6);
            return (
              <rect key={`d${i}`} x={i * step + step * 0.62} y={up ? mid - h : mid + 1} width={step * 0.32} height={h} fill="none" stroke={C.chalk} strokeWidth={1.4} strokeDasharray="3 3" opacity={o * 0.8} />
            );
          })}
        </svg>
        <div style={{ display: "flex", gap: 26, marginTop: 18, fontFamily: F.mono, fontSize: 17, color: C.mute }}>
          <span style={enter(f, bPads + 10)}>▮ real data, padded up to a bucket</span>
          <span style={enter(f, bDummy + 4)}>▯ dummy packets</span>
        </div>
      </Panel>
      <div style={{ position: "absolute", left: 160, top: 812, ...fade(enter(f, bSizes + 4), 1 - toLeft) }}>
        <div style={{ fontFamily: F.ui, fontSize: 22, color: C.chalk }}>
          Distinct incoming packet sizes: <b style={{ fontFamily: F.mono }}>{thousands(num("m1_distinct_down_m0"))}</b> → <b style={{ fontFamily: F.mono, color: C.amber }}>{num("m1_distinct_down_m1")}</b>
        </div>
        <Source k="m1_distinct_down_m1" style={{ marginTop: 6 }} />
      </div>

      {/* left, later: where the signal went */}
      <Panel style={{ position: "absolute", left: 160, top: 230, width: 820, height: 560, padding: "22px 26px", opacity: toLeft, translate: `0px ${(1 - toLeft) * 30}px` }} accent={C.amber}>
        <Kicker color={C.amber}>Where the model looks · RF importance</Kicker>
        <div style={{ marginTop: 10, display: "flex", gap: 24, fontFamily: F.mono, fontSize: 16, color: C.mute }}>
          <span>▮ Mode 0</span>
          <span style={{ color: C.amber }}>▮ Mode 1</span>
        </div>
        {[
          ["early", "First packets' sizes"],
          ["cumul", "Cumulative byte curve"],
          ["timing", "Timing"],
        ].map(([k, name], i) => {
          const a = imp0[k];
          const b = imp1[k];
          const v = a + (b - a) * shift;
          const W = 700;
          return (
            <div key={k} style={{ marginTop: 38, ...enter(f, bPadding + 4 + i * 4, { dur: 12 }) }}>
              <div style={{ display: "flex", justifyContent: "space-between", fontFamily: F.ui, fontSize: 26, color: C.chalk }}>
                <span>{name}</span>
                <span style={{ fontFamily: F.mono }}>
                  {pct(a)} → <span style={{ color: C.amber }}>{pct(v)}</span>
                </span>
              </div>
              <div style={{ marginTop: 10, height: 16, width: (a / 0.5) * W, background: C.dim, borderRadius: 2 }} />
              <div style={{ marginTop: 5, height: 16, width: Math.max(2, (v / 0.5) * W), background: C.amber, borderRadius: 2 }} />
            </div>
          );
        })}
        <Source k="exp2_imp_rf_m1" style={{ position: "absolute", left: 26, bottom: 22 }} text="results/exp2/metrics.json · importance_groups" />
      </Panel>

      {/* right: accuracy */}
      <Panel style={{ position: "absolute", left: 1040, top: 230, width: 720, height: 560, padding: "20px 26px", ...enter(f, 6, { dy: 30 }) }}>
        <Kicker color={C.alert}>Site named correctly · Random Forest</Kicker>
        <svg width={668} height={380} style={{ marginTop: 22, overflow: "visible" }}>
          {(() => {
            const base = 350;
            const H = 300;
            const cy = base - chance * H;
            return (
              <>
                <line x1={0} x2={668} y1={base} y2={base} stroke={C.rule} />
                <line x1={0} x2={668} y1={cy} y2={cy} stroke={C.mute} strokeDasharray="6 6" opacity={0.7} />
                <text x={668} y={cy - 8} fill={C.mute} fontFamily={F.mono} fontSize={15} textAnchor="end">
                  chance {pct(chance)}
                </text>
                {bars.map(([name, v, col, at], i) => {
                  const o = ramp(f, at, at + 10);
                  const x = 30 + i * 220;
                  const h = v * H;
                  return (
                    <g key={name} opacity={o}>
                      <rect x={x} y={base - h} width={150} height={h} fill={col} opacity={i === 0 ? 0.55 : 1} rx={2} />
                      <text x={x + 75} y={base - h - 14} fill={C.chalk} fontFamily={F.display} fontWeight={700} fontSize={46} textAnchor="middle">
                        {pct(v)}
                      </text>
                    </g>
                  );
                })}
              </>
            );
          })()}
        </svg>
        <div style={{ display: "flex", marginTop: 6 }}>
          {bars.map(([name, , , at]) => (
            <div key={name} style={{ width: 220, paddingRight: 30, fontFamily: F.ui, fontSize: 18, color: C.mute, lineHeight: 1.25, opacity: ramp(f, at, at + 10) }}>
              {name}
            </div>
          ))}
        </div>
        <Source k="exp2_rf_aware" style={{ position: "absolute", left: 26, bottom: 22 }} />
      </Panel>
      <div style={{ position: "absolute", left: 1040, top: 812, display: "flex", alignItems: "center", gap: 16, ...pop(f, b48, 12) }}>
        <Pill color={C.azure} size={22}>
          Cost · {signedPct(num("m1_bo"))} bandwidth
        </Pill>
        <Source k="m1_bo" />
      </div>
      <div style={{ position: "absolute", left: 1040, top: 862, fontFamily: F.mono, fontSize: 16, color: C.dim, opacity: interpolate(f, [b48 + 6, b48 + 16], [0, 1], CLAMP) }}>
        Mode 1 never delays real data
      </div>
    </AbsoluteFill>
  );
};
