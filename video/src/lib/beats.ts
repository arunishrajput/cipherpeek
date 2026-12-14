import words from "../data/words.json";
import { FPS, TEMPO, block } from "../timeline";

export type Word = { text: string; start: number; end: number }; // seconds in the final (sped-up) clip

const norm = (s: string) => s.toLowerCase().replace(/[^a-z0-9'-]/g, "");

export const sceneWords = (id: string): Word[] => {
  const raw = (words as unknown as Record<string, [string, number, number][]>)[id];
  if (!raw) throw new Error(`no words for ${id}`);
  return raw.map(([text, s, e]) => ({ text, start: s / TEMPO, end: e / TEMPO }));
};

/**
 * beat("53") → the frame (relative to the scene's block start) at which the narrator starts saying
 * "53". `occ` picks the n-th occurrence; `offset` shifts in seconds. Throws if the word is missing,
 * so a script edit can't silently desync an animation.
 */
export const beatsFor = (id: string) => {
  const ws = sceneWords(id);
  const pre = block(id).preroll;
  const find = (word: string, occ: number) => {
    let n = 0;
    const exact = /[.,:;!?…]/.test(word); // "set." must not match an earlier bare "set"
    for (const w of ws) {
      const hit = exact ? w.text.toLowerCase() === word.toLowerCase() : norm(w.text) === norm(word);
      if (hit && ++n === occ) return w;
    }
    throw new Error(`beat "${word}" #${occ} not found in ${id}`);
  };
  const beat = (word: string, occ = 1, offset = 0) => Math.round(pre + (find(word, occ).start + offset) * FPS);
  const beatEnd = (word: string, occ = 1, offset = 0) => Math.round(pre + (find(word, occ).end + offset) * FPS);
  return { beat, beatEnd };
};
