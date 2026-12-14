import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { CheckIcon } from "../components/icons";
import { ActHeader, Kicker, Source } from "../components/ui";
import { countUp, enter, pop } from "../lib/anim";
import { beatsFor } from "../lib/beats";
import { list, num, pct } from "../lib/data";
import { C, CLAMP, F } from "../lib/theme";

export const S5Act1: React.FC = () => {
  const f = useCurrentFrame();
  const { beat } = beatsFor("s5_act1");
  const sites = list<string[]>("exp1_classes");
  const rounds = list<string[]>("exp1_rounds");
  const top1 = num("exp1_rf_top1");
  const chance = num("chance_top1");
  const bTwelve = beat("twelve");
  const bHundreds = beat("hundreds");
  const bTimes = beat("times,");
  const bTested = beat("tested");
  const bSeen = beat("seen.");
  const bDataset = beat("dataset,");
  const bDefense = beat("defense,");
  const bTime = beat("time,");
  const bBlind = beat("blind");
  const b8 = beat("8");

  const foldLen = (bSeen + 12 - bTested) / rounds.length;
  const fold = f >= bTested && f < bSeen + 12 ? Math.floor((f - bTested) / foldLen) : -1;
  const allDone = f >= bSeen + 12;
  const acc = countUp(f, bDefense, bTime + 4, 0, top1);
  const ch = countUp(f, bBlind, b8 + 6, 0, chance);

  return (
    <AbsoluteFill>
      <ActHeader act="ACT 1" mode="No defense · Mode 0" color={C.mute} style={enter(f, 2)} />

      {/* left: the data */}
      <Kicker style={{ position: "absolute", left: 160, top: 228, ...enter(f, bTwelve - 6) }}>Our {sites.length} monitored sites</Kicker>
      <div style={{ position: "absolute", left: 160, top: 268, width: 740, display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 12 }}>
        {sites.map((s, i) => (
          <div key={s} style={{ height: 52, display: "flex", alignItems: "center", justifyContent: "center", background: C.slate, border: `1px solid ${C.rule}`, borderRadius: 5, fontFamily: F.ui, fontWeight: 700, fontSize: 21, color: C.chalk, ...pop(f, bTwelve + i * 2, 10) }}>
            {s}
          </div>
        ))}
      </div>
      <div style={{ position: "absolute", left: 160, top: 482, display: "flex", gap: 56 }}>
        <div style={enter(f, bHundreds - 2)}>
          <div style={{ fontFamily: F.display, fontWeight: 700, fontSize: 84, color: C.chalk, lineHeight: 1 }}>{Math.round(countUp(f, bHundreds, bHundreds + 16, 0, num("exp1_n_traces")))}</div>
          <div style={{ fontFamily: F.ui, fontSize: 21, color: C.mute }}>page loads through the tunnel</div>
        </div>
        <div style={enter(f, bTimes - 2)}>
          <div style={{ fontFamily: F.display, fontWeight: 700, fontSize: 84, color: C.chalk, lineHeight: 1 }}>{rounds.length}</div>
          <div style={{ fontFamily: F.ui, fontSize: 21, color: C.mute }}>separate collection rounds</div>
        </div>
      </div>
      <div style={{ position: "absolute", left: 160, top: 650, ...enter(f, bTested - 4) }}>
        <Kicker>Test on a round it never saw · repeat for each round</Kicker>
        <div style={{ marginTop: 14, display: "flex", gap: 12 }}>
          {rounds.map((r, i) => {
            const test = i === fold;
            return (
              <div key={r} style={{ width: 136, height: 74, borderRadius: 5, border: `2px solid ${test ? C.amber : allDone ? C.ok : C.rule}`, background: test ? "rgba(255,176,0,0.14)" : C.slate, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", gap: 2 }}>
                <span style={{ fontFamily: F.mono, fontSize: 20, color: C.chalk }}>{r}</span>
                <span style={{ fontFamily: F.mono, fontSize: 15, letterSpacing: "0.1em", color: test ? C.amber : allDone ? C.ok : C.dim, display: "flex", alignItems: "center", gap: 4 }}>
                  {allDone ? (
                    <>
                      <CheckIcon size={14} stroke={4} /> TESTED
                    </>
                  ) : test ? (
                    "TEST"
                  ) : (
                    "TRAIN"
                  )}
                </span>
              </div>
            );
          })}
        </div>
      </div>

      {/* right: the result */}
      <div style={{ position: "absolute", left: 1000, top: 228, width: 760, ...enter(f, bDataset - 4) }}>
        <Kicker color={C.alert}>Site named correctly · no defense</Kicker>
        <div style={{ marginTop: 6, fontFamily: F.display, fontWeight: 700, fontSize: 230, lineHeight: 0.95, color: C.alert, letterSpacing: "-0.01em" }}>{pct(acc)}</div>
        <div style={{ marginTop: 34 }}>
          {[
            ["Our attacker (Random Forest)", acc, C.alert, bDefense],
            ["Blind guessing · 1 in 12", ch, C.dim, bBlind],
          ].map(([name, v, col, b]) => (
            <div key={name as string} style={{ marginBottom: 22, ...enter(f, (b as number) - 4, { dur: 12 }) }}>
              <div style={{ display: "flex", justifyContent: "space-between", fontFamily: F.ui, fontSize: 22, color: C.chalk }}>
                <span>{name}</span>
                <span style={{ fontFamily: F.mono, color: col as string }}>{pct(v as number)}</span>
              </div>
              <div style={{ marginTop: 8, height: 22, background: C.slate, borderRadius: 3, overflow: "hidden" }}>
                <div style={{ width: `${(v as number) * 100}%`, height: "100%", background: col as string }} />
              </div>
            </div>
          ))}
        </div>
        <Source k="exp1_rf_top1" text={`results/exp1/metrics.json · mean of ${rounds.length} held-out rounds`} style={enter(f, bTime)} />
        <div style={{ marginTop: 10, fontFamily: F.mono, fontSize: 16, color: C.dim, opacity: interpolate(f, [b8, b8 + 10], [0, 1], CLAMP) }}>
          Control with shuffled labels: {pct(num("exp1_shuffled_rf"))} · on our dataset only (12 sites, one network)
        </div>
      </div>
    </AbsoluteFill>
  );
};
