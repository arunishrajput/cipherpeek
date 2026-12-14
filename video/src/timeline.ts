// Scene timing, driven by the narration clips. Each clip was loudness-normalised and sped up by
// TEMPO with a pitch-preserving filter (public/voiceover/final/*.wav); DUR is each final clip's length
// (ffprobe). Word timestamps in data/words.json are for the original clips, so they scale by 1/TEMPO.

export const FPS = 30;
export const WIDTH = 1920;
export const HEIGHT = 1080;
export const TEMPO = 1.05;

const DUR: Record<string, number> = {
  s1_hook: 11.054021,
  s2_concept: 16.081583,
  s3_research: 20.183021,
  s4_build: 23.780479,
  s5_act1: 14.638354,
  s6_act2: 20.94975,
  s7_act3: 35.596354,
  s8_live: 16.618521,
  s9_close: 9.835188,
};

export const CHAPTERS: Record<string, { num: string; title: string }> = {
  s1_hook: { num: "00", title: "The leak" },
  title: { num: "00", title: "CipherPeek" },
  s2_concept: { num: "01", title: "The idea" },
  s3_research: { num: "02", title: "The research" },
  s4_build: { num: "03", title: "What we built" },
  s5_act1: { num: "04", title: "Act 1 · No defense" },
  s6_act2: { num: "05", title: "Act 2 · Naive padding" },
  s7_act3: { num: "06", title: "Act 3 · Morphing" },
  s8_live: { num: "07", title: "Live & reproducible" },
  s9_close: { num: "08", title: "Takeaway" },
};

const LEAD = 0.9; // before the first words
const TAIL = 0.25; // after a scene's last word
const PRE = 0.35; // before a scene's first word
const TITLE = 2.0; // title sting after the hook
const END = 3.0; // end card after the last words

export type Block = {
  id: string;
  kind: "scene" | "title";
  from: number; // frames
  dur: number; // frames
  preroll: number; // frames from block start to its first word
  audioFrom: number; // frames (global)
  audioDur: number; // frames
};

const build = (): { blocks: Block[]; total: number } => {
  const order = ["s1_hook", "title", "s2_concept", "s3_research", "s4_build", "s5_act1", "s6_act2", "s7_act3", "s8_live", "s9_close"];
  const out: Block[] = [];
  let t = 0;
  for (const id of order) {
    if (id === "title") {
      out.push({ id, kind: "title", from: t, dur: TITLE, preroll: 0, audioFrom: 0, audioDur: 0 } as Block);
      t += TITLE;
      continue;
    }
    const pre = id === "s1_hook" ? LEAD : PRE;
    const tail = id === "s9_close" ? END : TAIL;
    const dur = pre + DUR[id] + tail;
    out.push({ id, kind: "scene", from: t, dur, preroll: pre, audioFrom: t + pre, audioDur: DUR[id] } as Block);
    t += dur;
  }
  // seconds → frames, contiguous
  const f = (s: number) => Math.round(s * FPS);
  const blocks = out.map((b) => ({
    ...b,
    from: f(b.from),
    dur: f(b.from + b.dur) - f(b.from),
    preroll: f(b.preroll),
    audioFrom: f(b.audioFrom),
    audioDur: Math.ceil(b.audioDur * FPS),
  }));
  return { blocks, total: f(t) };
};

export const { blocks: BLOCKS, total: TOTAL_FRAMES } = build();
export const block = (id: string): Block => {
  const b = BLOCKS.find((x) => x.id === id);
  if (!b) throw new Error(`no block ${id}`);
  return b;
};
