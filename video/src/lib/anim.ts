import type { CSSProperties } from "react";
import { interpolate, random } from "remotion";
import { CLAMP, EI, EO } from "./theme";

/** 0→1 between frames a and b (eased, clamped). */
export const ramp = (f: number, a: number, b: number, ease = EO) =>
  interpolate(f, [a, b], [0, 1], { ...CLAMP, easing: ease });

/** Fade/slide/blur in at `at`, optionally out at `out`. */
export const enter = (f: number, at: number, opts: { dur?: number; dy?: number; dx?: number; out?: number; outDur?: number; blur?: number } = {}): CSSProperties => {
  const { dur = 16, dy = 26, dx = 0, out, outDur = 10, blur = 8 } = opts;
  const p = ramp(f, at, at + dur);
  const q = out === undefined ? 0 : ramp(f, out, out + outDur, EI);
  return {
    opacity: p * (1 - q),
    translate: `${(1 - p) * dx}px ${(1 - p) * dy - q * 12}px`,
    filter: blur ? `blur(${(1 - p) * blur + q * 4}px)` : undefined,
  };
};

/** Multiply a style's opacity (keeps enter()'s fade and adds another). */
export const fade = (style: CSSProperties, k: number): CSSProperties => ({ ...style, opacity: ((style.opacity as number) ?? 1) * k });

/** Pop with a little overshoot. */
export const pop = (f: number, at: number, dur = 14) => {
  const t = Math.max(0, Math.min(1, (f - at) / dur));
  const back = 1.70158 * 1.4;
  const s = t === 0 ? 0 : 1 + (back + 1) * Math.pow(t - 1, 3) + back * Math.pow(t - 1, 2);
  return { opacity: Math.min(1, t * 2.5), scale: String(Math.max(0, s)) };
};

/** Count-up value between frames. */
export const countUp = (f: number, a: number, b: number, from: number, to: number) =>
  interpolate(f, [a, b], [from, to], { ...CLAMP, easing: EO });

const GLYPHS = "ABCDEF0123456789#%&*+=/<>";
/** Text that "decrypts" from random glyphs, settling left to right between frames a and b. */
export const scramble = (text: string, f: number, a: number, b: number, seed = "s") => {
  const p = interpolate(f, [a, b], [0, 1], CLAMP);
  const settled = Math.floor(p * text.length);
  if (f < a) return "";
  return text
    .split("")
    .map((ch, i) => {
      if (ch === " " || i < settled) return ch;
      const r = random(`${seed}-${i}-${Math.floor(f / 2)}`);
      return GLYPHS[Math.floor(r * GLYPHS.length)];
    })
    .join("");
};
