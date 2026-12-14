import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { TraceBars } from "../components/TraceBars";
import { CheckIcon } from "../components/icons";
import { ActHeader, Kicker, ModeSwitch, Panel, Pill, Source } from "../components/ui";
import { countUp, enter, fade, ramp } from "../lib/anim";
import { beatsFor } from "../lib/beats";
import { list, m2Set, num, pct, signedPct, thousands, traces } from "../lib/data";
import { C, CLAMP, EIO, F } from "../lib/theme";

const CHIP_W = 112;
const CHIP_GAP = 8;
const CL_PAD = 12;
const CL_W = 3 * CHIP_W + 2 * CHIP_GAP + 2 * CL_PAD;
const CL_GAP = 32;
const CL_X0 = 160;
const ROW_Y = 244;

export const S7Act3: React.FC = () => {
  const f = useCurrentFrame();
  const { beat } = beatsFor("s7_act3");
  const sets = list<string[][]>("m2_sets");
  const classes = list<string[]>("exp1_classes");
  const K = num("m2_K");

  const bMode = beat("Mode");
  const bInspired = beat("Inspired");
  const bTor = beat("Tor,");
  const bGroup = beat("group");
  const bSets = beat("sets");
  const bThree = beat("three,");
  const bReshape = beat("reshape");
  const bSame = beat("same");
  const bTemplates = beat("templates.");
  const bSet = beat("set.");
  const bDesign = beat("design.");
  const bBut = beat("But");
  const b56 = beat("56");
  const b33 = beat("33");
  const bSim = beat("simulator");
  const bLeaks = beat("leaks");
  const bReport = beat("report");
  const bPrice = beat("price:");
  const b682 = beat("682");
  const b54 = beat("54");

  const citeOut = ramp(f, bGroup - 8, bGroup + 6);
  const regroup = ramp(f, bSets - 4, bThree + 10, EIO);
  const hiSet = sets.findIndex((s) => s.includes("python"));
  const morph = ramp(f, bSame - 6, bTemplates + 14, EIO);
  const toCost = ramp(f, bPrice - 6, bPrice + 10, EIO);

  // chip positions: one alphabetical row → four anonymity sets
  const rowX = (i: number) => 160 + i * 133;
  const chipPos = (site: string) => {
    const r = classes.indexOf(site);
    const c = sets.findIndex((s) => s.includes(site));
    const j = sets[c].indexOf(site);
    const x0 = rowX(r);
    const x1 = CL_X0 + c * (CL_W + CL_GAP) + CL_PAD + j * (CHIP_W + CHIP_GAP);
    return x0 + (x1 - x0) * regroup;
  };

  const within = num("m2_within");
  const chance3 = num("m2_chance_within");
  const sim = num("m2_sim_within");
  const rows: [string, number, string, number, string?][] = [
    ["Retrained attacker · LIVE", countUp(f, b56 - 8, b56 + 12, 0, within), C.alert, b56 - 10],
    [`Pure guessing · 1 in ${K}`, countUp(f, b33 - 6, b33 + 12, 0, chance3), C.dim, b33 - 8],
    ["Our simulator's prediction", countUp(f, bSim, bSim + 16, 0, sim), C.sim, bSim - 4, "dashed"],
  ];
  const BW = 470;

  return (
    <AbsoluteFill>
      <ActHeader act="ACT 3" mode="Morphing · Mode 2" color={C.ok} style={enter(f, 2)}>
        <div style={{ marginLeft: 10, ...enter(f, bMode - 6) }}>
          <ModeSwitch from="MODE 1" to="MODE 2" p={ramp(f, bMode + 2, bMode + 12)} color={C.ok} />
        </div>
      </ActHeader>

      {/* citation */}
      <AbsoluteFill style={{ alignItems: "center", justifyContent: "center", opacity: 1 - citeOut, translate: `0px ${-citeOut * 40}px` }}>
        <Panel style={{ width: 1080, padding: "30px 40px", ...enter(f, bInspired - 6, { dy: 30 }) }} accent={C.ok}>
          <Kicker color={C.ok}>Inspired by</Kicker>
          <div style={{ fontFamily: F.display, fontWeight: 700, fontSize: 108, color: C.chalk, lineHeight: 1, marginTop: 6 }}>Chameleon</div>
          <div style={{ fontFamily: F.ui, fontSize: 25, color: C.mute, marginTop: 12, lineHeight: 1.35 }}>Robust Defense Against Tor Website Fingerprinting via Many-to-Many Traffic Morphing</div>
          <div style={{ fontFamily: F.mono, fontSize: 18, color: C.dim, marginTop: 10 }}>Cui, Wei, Shen et al. · arXiv:2608.20160 · 2026 preprint</div>
          <div style={{ marginTop: 22, display: "flex", alignItems: "center", gap: 16, ...enter(f, bTor - 6, { dy: 12 }) }}>
            <Pill color={C.amber} size={18}>
              adapted from Tor to our HTTPS tunnel
            </Pill>
            <span style={{ fontFamily: F.mono, fontSize: 16, color: C.dim, whiteSpace: "nowrap" }}>many-to-many morphing · radix-trie template sync</span>
          </div>
        </Panel>
      </AbsoluteFill>

      {/* anonymity sets */}
      <AbsoluteFill style={{ opacity: ramp(f, bGroup - 4, bGroup + 8) }}>
        {sets.map((s, c) => {
          const hi = c === hiSet ? ramp(f, bReshape - 4, bReshape + 8) : 0;
          return (
            <div
              key={c}
              style={{
                position: "absolute",
                left: CL_X0 + c * (CL_W + CL_GAP),
                top: ROW_Y - CL_PAD,
                width: CL_W,
                height: 50 + 2 * CL_PAD,
                borderRadius: 8,
                border: `1.5px solid ${hi > 0 ? C.amber : C.rule}`,
                background: hi > 0 ? "rgba(255,176,0,0.08)" : "rgba(24,34,53,0.5)",
                opacity: ramp(f, bThree - 2, bThree + 10),
                boxShadow: hi > 0 ? `0 0 30px rgba(255,176,0,${0.3 * hi})` : undefined,
              }}
            />
          );
        })}
        {classes.map((site) => {
          const inSet = sets[hiSet].includes(site);
          return (
            <div
              key={site}
              style={{
                position: "absolute",
                left: chipPos(site),
                top: ROW_Y,
                width: CHIP_W,
                height: 50,
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                background: C.slate,
                border: `1px solid ${C.rule}`,
                borderRadius: 5,
                fontFamily: F.ui,
                fontWeight: 700,
                fontSize: 18,
                color: inSet && f > bReshape ? C.amber : C.chalk,
              }}
            >
              {site}
            </div>
          );
        })}
        <div style={{ position: "absolute", right: 160, top: 128, fontFamily: F.mono, fontSize: 18, letterSpacing: "0.14em", color: C.mute, whiteSpace: "nowrap", opacity: ramp(f, bThree, bThree + 10) }}>
          ANONYMITY SETS OF {K} · CHOSEN FROM OUR OWN TRACES
        </div>
        <div style={{ position: "absolute", left: CL_X0 + hiSet * (CL_W + CL_GAP), top: ROW_Y + 74, width: 700, whiteSpace: "nowrap", display: "flex", alignItems: "center", gap: 8, fontFamily: F.mono, fontSize: 17, color: C.alert, ...enter(f, bSet - 6, { dy: 8 }) }}>
          <CheckIcon size={18} color={C.alert} stroke={4} /> attacker finds the set: {pct(num("m2_set_level"))}
          <span style={{ color: C.dim, ...enter(f, bDesign - 2, { dy: 0 }) }}>· by design</span>
        </div>
      </AbsoluteFill>

      {/* left: real traces morph into one template */}
      <Panel style={{ position: "absolute", left: 160, top: 360, width: 860, height: 520, padding: "20px 24px", ...fade(enter(f, bReshape - 6, { dy: 30 }), 1 - toCost) }} accent={C.amber}>
        <Kicker color={morph > 0.5 ? C.ok : C.amber}>{morph > 0.5 ? "Mode 2 · one shared template" : "Mode 0 · three different shapes"}</Kicker>
        {m2Set.map((site, i) => {
          const a = traces[`m0_${site}`];
          const b = traces[`m2_${site}`];
          const tr = morph > 0.5 ? b : a;
          return (
            <div key={site} style={{ position: "relative", marginTop: i === 0 ? 18 : 10, height: 130, display: "flex", alignItems: "center", ...enter(f, bReshape + i * 4, { dur: 12 }) }}>
              <div style={{ width: 196 }}>
                <div style={{ fontFamily: F.display, fontWeight: 700, fontSize: 40, color: C.chalk, lineHeight: 1 }}>{site}</div>
                <div style={{ marginTop: 6, fontFamily: F.mono, fontSize: 14, whiteSpace: "nowrap", color: morph > 0.5 ? C.ok : C.mute }}>
                  {thousands(tr.n_packets)} pkts · {tr.duration_s.toFixed(1)} s
                </div>
              </div>
              <TraceBars packets={a.packets} morphTo={b.packets} morph={morph} tMax={6.6} bins={120} width={600} height={124} reveal={ramp(f, bReshape + i * 4, bReshape + 26 + i * 4)} playhead={false} />
            </div>
          );
        })}
        <div style={{ position: "absolute", left: 24, bottom: 16, fontFamily: F.mono, fontSize: 15, color: C.dim }}>Real page loads from our datasets · same 6.6 s scale · Mode 2 sends fixed-size cells</div>
      </Panel>

      {/* left, later: the price */}
      <Panel style={{ position: "absolute", left: 160, top: 360, width: 860, height: 520, padding: "24px 28px", opacity: toCost, translate: `0px ${(1 - toCost) * 30}px` }} accent={C.azure}>
        <Kicker color={C.azure}>The price of Mode 2 · compared with no defense</Kicker>
        {[
          ["Bandwidth", num("m2_bo"), b682, "m2_bo", "extra bytes on the wire"],
          ["Page-load time", num("m2_to_page"), b54, "m2_to_page", "interleaved session"],
        ].map(([name, v, b, k, note]) => {
          const p = ramp(f, (b as number) - 6, (b as number) + 18, EIO);
          const unit = 82; // px per 100 % (bars to the same scale)
          return (
            <div key={name as string} style={{ marginTop: 36, opacity: ramp(f, (b as number) - 14, (b as number) - 4) }}>
              <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between" }}>
                <span style={{ fontFamily: F.ui, fontSize: 25, color: C.chalk }}>{name as string}</span>
                <span style={{ fontFamily: F.display, fontWeight: 700, fontSize: 64, color: C.amber, lineHeight: 1 }}>{signedPct((v as number) * p)}</span>
              </div>
              <div style={{ marginTop: 10, display: "flex", height: 26 }}>
                <div style={{ width: unit, background: C.azure, borderRadius: "3px 0 0 3px" }} />
                <div style={{ width: (v as number) * unit * p, background: C.amber, borderRadius: "0 3px 3px 0" }} />
              </div>
              <Source k={k as string} style={{ marginTop: 8 }} text={`${(k as string) === "m2_bo" ? "results/exp3/metrics.json" : "results/exp3/overhead_interleaved.json"} · ${note}`} />
            </div>
          );
        })}
        <div style={{ position: "absolute", left: 28, bottom: 18, fontFamily: F.mono, fontSize: 15, color: C.dim }}>
          <span style={{ color: C.azure }}>▮</span> without defense = 100 % · <span style={{ color: C.amber }}>▮</span> added by Mode 2 · same scale · mean over sites
        </div>
      </Panel>

      {/* right: inside the set */}
      <Panel style={{ position: "absolute", left: 1060, top: 360, width: 700, height: 520, padding: "20px 26px", ...enter(f, bBut - 6, { dy: 30 }) }} accent={C.alert}>
        <Kicker color={C.alert}>Inside one set · right site named</Kicker>
        {rows.map(([name, v, col, at, dashed]) => (
          <div key={name} style={{ marginTop: 30, opacity: ramp(f, at, at + 10) }}>
            <div style={{ display: "flex", justifyContent: "space-between", fontFamily: F.ui, fontSize: 21, color: C.chalk }}>
              <span style={{ color: col === C.sim ? C.sim : C.chalk }}>{name}</span>
              <span style={{ fontFamily: F.display, fontWeight: 700, fontSize: 42, color: col, lineHeight: 1 }}>{pct(v)}</span>
            </div>
            <div style={{ marginTop: 8, height: 22, width: BW, background: C.slate2, borderRadius: 3, position: "relative" }}>
              <div style={{ position: "absolute", left: 0, top: 0, height: "100%", width: v * BW, background: dashed ? "transparent" : col, border: dashed ? `2px dashed ${col}` : undefined, borderRadius: 3, boxSizing: "border-box" }} />
            </div>
          </div>
        ))}
        <div style={{ marginTop: 26, ...enter(f, bLeaks - 4, { dy: 10 }) }}>
          <Pill color={C.alert} size={16}>
            Live: +{(num("m2_gap_within") * 100).toFixed(1)} points above simulated
          </Pill>
          <div style={{ marginTop: 8, fontFamily: F.ui, fontSize: 18, color: C.mute }}>Loads that outgrow their template still show through.</div>
        </div>
        <div style={{ position: "absolute", left: 26, bottom: 18 }}>
          <Source k="m2_within" text="results/exp3/metrics.json · strongest attacker (RF)" />
          <div style={{ marginTop: 6, fontFamily: F.mono, fontSize: 15, color: C.dim, opacity: interpolate(f, [bReport, bReport + 10], [0, 1], CLAMP) }}>
            <span style={{ color: C.sim }}>SIMULATED</span> and LIVE kept apart · reported in docs/RESULTS.md
          </div>
        </div>
      </Panel>
    </AbsoluteFill>
  );
};
