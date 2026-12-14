import React, { useMemo } from "react";
import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { sceneWords } from "../lib/beats";
import { C, CLAMP, F } from "../lib/theme";
import { BLOCKS, FPS } from "../timeline";

type W = { text: string; s: number; e: number }; // global frames
type Page = { words: W[]; s: number; e: number };

const MAX_WORDS = 9;

const buildPages = (): Page[] => {
  const pages: Page[] = [];
  for (const b of BLOCKS) {
    if (b.kind !== "scene") continue;
    const ws: W[] = sceneWords(b.id).map((w) => ({ text: w.text, s: b.audioFrom + w.start * FPS, e: b.audioFrom + w.end * FPS }));
    // 1) clauses: break after punctuation; 2) pack clauses into pages of ≤ MAX_WORDS;
    //    a clause longer than that is split into even chunks (no orphaned last word).
    const clauses: W[][] = [];
    let cur: W[] = [];
    ws.forEach((w, i) => {
      cur.push(w);
      if (i === ws.length - 1 || /[.,:;!?…]$/.test(w.text)) {
        clauses.push(cur);
        cur = [];
      }
    });
    let page: W[] = [];
    const flush = () => {
      if (page.length) pages.push({ words: page, s: page[0].s, e: page[page.length - 1].e });
      page = [];
    };
    for (const c of clauses) {
      if (c.length > MAX_WORDS) {
        flush();
        const n = Math.ceil(c.length / MAX_WORDS);
        const size = Math.ceil(c.length / n);
        for (let k = 0; k < c.length; k += size) {
          page = c.slice(k, k + size);
          flush();
        }
        continue;
      }
      const endsSentence = page.length > 0 && /[.!?…:]$/.test(page[page.length - 1].text);
      if (page.length + c.length > MAX_WORDS || endsSentence) flush();
      page.push(...c);
    }
    flush();
  }
  return pages;
};

/** Narration captions, phrase by phrase, with the spoken word lit. */
export const Captions: React.FC = () => {
  const f = useCurrentFrame();
  const pages = useMemo(buildPages, []);
  const idx = pages.findIndex((p, i) => f >= p.s - 3 && f < (pages[i + 1] ? Math.min(pages[i + 1].s - 3, p.e + 24) : p.e + 24));
  if (idx < 0) return null;
  const page = pages[idx];
  const fadeIn = interpolate(f, [page.s - 3, page.s + 3], [0, 1], CLAMP);
  const fadeOut = interpolate(f, [page.e + 16, page.e + 24], [1, 0], CLAMP);
  return (
    <AbsoluteFill style={{ justifyContent: "flex-end", alignItems: "center", paddingBottom: 46, pointerEvents: "none" }}>
      <div
        style={{
          opacity: Math.min(fadeIn, fadeOut),
          maxWidth: 1500,
          textAlign: "center",
          fontFamily: F.ui,
          fontSize: 34,
          lineHeight: 1.35,
          padding: "10px 26px",
          borderRadius: 8,
          background: "rgba(8,12,22,0.66)",
          boxShadow: "0 8px 30px rgba(0,0,0,0.35)",
        }}
      >
        {page.words.map((w, i) => {
          const spoken = f >= w.s;
          const active = f >= w.s && f < w.e + 2;
          return (
            <span key={i} style={{ color: spoken ? C.chalk : "rgba(163,177,199,0.55)", textShadow: active ? `0 0 18px rgba(255,176,0,0.35)` : undefined }}>
              {w.text}
              {i < page.words.length - 1 ? " " : ""}
            </span>
          );
        })}
      </div>
    </AbsoluteFill>
  );
};
