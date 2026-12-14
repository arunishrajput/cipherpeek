import "./lib/fonts";
import React from "react";
import { AbsoluteFill, Sequence } from "remotion";
import { Background } from "./components/Background";
import { Captions } from "./components/Captions";
import { HUD, SceneShell, Wipes } from "./components/Chrome";
import { C, F } from "./lib/theme";
import { S1Hook } from "./scenes/S1Hook";
import { S2Concept } from "./scenes/S2Concept";
import { S3Research } from "./scenes/S3Research";
import { S4Build } from "./scenes/S4Build";
import { S5Act1 } from "./scenes/S5Act1";
import { S6Act2 } from "./scenes/S6Act2";
import { S7Act3 } from "./scenes/S7Act3";
import { S8Live } from "./scenes/S8Live";
import { S9Close } from "./scenes/S9Close";
import { Title } from "./scenes/Title";
import { Soundtrack } from "./Soundtrack";
import { BLOCKS } from "./timeline";

const Placeholder: React.FC<{ dur: number; id?: string }> = ({ id }) => (
  <AbsoluteFill style={{ alignItems: "center", justifyContent: "center", fontFamily: F.mono, fontSize: 40, color: C.dim }}>{id}</AbsoluteFill>
);

export const SCENES: Record<string, React.FC<{ dur: number }>> = {
  s1_hook: S1Hook,
  title: Title,
  s2_concept: S2Concept,
  s3_research: S3Research,
  s4_build: S4Build,
  s5_act1: S5Act1,
  s6_act2: S6Act2,
  s7_act3: S7Act3,
  s8_live: S8Live,
  s9_close: S9Close,
};

export const Main: React.FC<{ captions?: boolean }> = ({ captions = true }) => (
  <AbsoluteFill style={{ background: C.ink }}>
    <Background />
    {BLOCKS.map((b) => {
      const Scene = SCENES[b.id];
      return (
        <Sequence key={b.id} from={b.from} durationInFrames={b.dur} name={b.id}>
          <SceneShell dur={b.dur} zoom={b.kind === "title" ? 0 : 0.02}>
            {Scene ? <Scene dur={b.dur} /> : <Placeholder dur={b.dur} id={b.id} />}
          </SceneShell>
        </Sequence>
      );
    })}
    <Wipes />
    <HUD />
    {captions && <Captions />}
    <Soundtrack />
  </AbsoluteFill>
);
