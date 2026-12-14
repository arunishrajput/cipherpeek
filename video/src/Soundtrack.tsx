import React from "react";
import { Audio } from "@remotion/media";
import { interpolate, Sequence, staticFile } from "remotion";
import { beatsFor } from "./lib/beats";
import { CLAMP } from "./lib/theme";
import { BLOCKS, TOTAL_FRAMES, block } from "./timeline";

const speech = BLOCKS.filter((b) => b.kind === "scene").map((b) => [b.audioFrom, b.audioFrom + b.audioDur] as const);

/** Music sits under the voice: ducked while someone is speaking, up in the gaps, title and end card. */
const musicVolume = (f: number) => {
  let duck = 0;
  for (const [a, e] of speech) duck = Math.max(duck, interpolate(f, [a - 10, a, e - 4, e + 12], [0, 1, 1, 0], CLAMP));
  const base = 0.17 + (0.42 - 0.17) * (1 - duck);
  const fadeIn = interpolate(f, [0, 20], [0.4, 1], CLAMP);
  const fadeOut = interpolate(f, [TOTAL_FRAMES - 45, TOTAL_FRAMES], [1, 0], CLAMP);
  return base * fadeIn * fadeOut;
};

type Cue = { at: number; src: string; volume: number };

const cues = (): Cue[] => {
  const out: Cue[] = [];
  const at = (id: string, word: string, occ = 1, offset = 0) => block(id).from + beatsFor(id).beat(word, occ, offset);
  // a soft whoosh under every scene change (the wipe)
  for (const b of BLOCKS.slice(1)) out.push({ at: b.from - 7, src: "sfx/whoosh.wav", volume: 0.32 });
  out.push({ at: block("title").from + 2, src: "sfx/shutter-modern.wav", volume: 0.22 });
  out.push({ at: at("s1_hook", "encrypted."), src: "sfx/switch.wav", volume: 0.25 });
  out.push({ at: at("s1_hook", "away."), src: "sfx/shutter-modern.wav", volume: 0.3 });
  out.push({ at: at("s6_act2", "switched"), src: "sfx/switch.wav", volume: 0.45 });
  out.push({ at: at("s7_act3", "Mode"), src: "sfx/switch.wav", volume: 0.45 });
  out.push({ at: at("s8_live", "site,") - 2, src: "sfx/mouse-click.wav", volume: 0.5 });
  out.push({ at: at("s5_act1", "time,"), src: "sfx/ding.wav", volume: 0.14 });
  out.push({ at: at("s8_live", "24"), src: "sfx/ding.wav", volume: 0.12 });
  for (const w of ["k-fingerprinting", "Deep", "followed:", "padding,", "cover", "morphing.", "Maybenot,"]) {
    out.push({ at: at("s3_research", w), src: "sfx/mouse-click.wav", volume: 0.12 });
  }
  return out;
};

export const Soundtrack: React.FC = () => (
  <>
    <Audio src={staticFile("music/bed_fit.wav")} volume={musicVolume} />
    {BLOCKS.filter((b) => b.kind === "scene").map((b) => (
      <Sequence key={b.id} from={b.audioFrom} durationInFrames={b.audioDur + 2} name={`voice ${b.id}`} layout="none">
        <Audio src={staticFile(`voiceover/final/${b.id}.wav`)} />
      </Sequence>
    ))}
    {cues().map((c, i) => (
      <Sequence key={i} from={Math.max(0, c.at)} durationInFrames={60} name={`sfx ${c.src}`} layout="none">
        <Audio src={staticFile(c.src)} volume={c.volume} />
      </Sequence>
    ))}
  </>
);
