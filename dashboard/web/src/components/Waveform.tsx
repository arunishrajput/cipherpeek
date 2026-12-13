// The encrypted packet waveform (FR-UI1), drawn like a seismic record: every packet the observer
// sees on the tunnel link is a bar, outgoing (to the exit) above the centre line, incoming below,
// height = length. Page loads the segmenter cut are shaded, and the observer's guess is pinned
// onto the load it was made from: the evidence and the verdict in one place.

import { useEffect, useRef } from "react";
import { store, type Seg } from "../lib/store";
import type { Source } from "../lib/types";

const MAX_LEN = 1448; // the tunnel's MSS: the largest TCP payload the observer can see
const BAR_PX = 2; // one column per 2 CSS px: each column draws the largest packet in it
const TICK_S = 5;

interface Props {
  windowS: number;
  segs: Seg[];
  openSeg: number | null;
  source: Source | null;
  connected: boolean;
}

function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

export function Waveform({ windowS, segs, openSeg, source, connected }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const quietRef = useRef<HTMLDivElement>(null);
  const propsRef = useRef({ windowS, segs, openSeg });
  propsRef.current = { windowS, segs, openSeg };

  useEffect(() => {
    const canvas = canvasRef.current!;
    const ctx = canvas.getContext("2d")!;
    const colors = {
      out: cssVar("--amber"),
      in: cssVar("--azure"),
      rule: cssVar("--rule"),
      chalk: cssVar("--chalk"),
      mute: cssVar("--mute"),
      shade: "rgba(233, 238, 246, 0.05)",
      pinBg: cssVar("--ink"),
    };
    let w = 0;
    let h = 0;
    let dpr = 1;
    const ro = new ResizeObserver(() => {
      const r = canvas.getBoundingClientRect();
      dpr = window.devicePixelRatio || 1;
      w = r.width;
      h = r.height;
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
    });
    ro.observe(canvas);
    let raf = 0;

    const draw = () => {
      raf = requestAnimationFrame(draw);
      if (!w || !h) return;
      const { windowS: win, segs: ss, openSeg: open } = propsRef.current;
      const rem = parseFloat(getComputedStyle(document.documentElement).fontSize);
      const edge = store.edge(performance.now());
      const t0 = edge - win;
      const X = (t: number) => ((t - t0) / win) * w;
      const pinH = rem * 2.6;
      const axisH = rem * 1.5;
      const top = pinH;
      const bottom = h - axisH;
      const mid = (top + bottom) / 2;
      const half = (bottom - top) / 2 - 2;

      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);

      // page loads the segmenter cut (kept) or is still reading (open)
      for (const s of ss) {
        if (!Number.isFinite(s.start_t) || (s.kept === false && s.end_t !== undefined)) continue;
        const x0 = X(s.start_t);
        const x1 = s.end_t !== undefined ? X(s.end_t) : s.seg_id === open ? w : x0;
        if (x1 < 0 || x0 > w) continue;
        ctx.fillStyle = colors.shade;
        ctx.fillRect(x0, top, Math.max(x1 - x0, 2), bottom - top);
        ctx.strokeStyle = colors.mute;
        ctx.setLineDash([3, 4]);
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(x0 + 0.5, top - rem * 0.3);
        ctx.lineTo(x0 + 0.5, bottom);
        ctx.stroke();
        ctx.setLineDash([]);
      }

      // the tunnel link: the centre line
      ctx.fillStyle = colors.rule;
      ctx.fillRect(0, mid - 0.5, w, 1);

      // packets: per 2-px column, the largest packet in each direction
      const cols = Math.ceil(w / BAR_PX);
      const up = new Float32Array(cols);
      const down = new Float32Array(cols);
      const pk = store.packets;
      let i = pk.length - 1;
      while (i > 0 && pk[i][0] >= t0) i--;
      for (; i < pk.length; i++) {
        const p = pk[i];
        if (!p || p[0] < t0) continue;
        const c = Math.floor(X(p[0]) / BAR_PX);
        if (c < 0 || c >= cols) continue;
        const v = Math.min(p[2] / MAX_LEN, 1);
        if (p[1] > 0) up[c] = Math.max(up[c], v);
        else down[c] = Math.max(down[c], v);
      }
      if (quietRef.current) {
        const empty = !pk.length || pk[pk.length - 1][0] < t0;
        quietRef.current.hidden = !empty;
      }
      const bw = BAR_PX - 0.5;
      ctx.fillStyle = colors.out;
      for (let c = 0; c < cols; c++) {
        if (up[c] > 0) {
          const bh = Math.max(up[c] * half, 1.5);
          ctx.fillRect(c * BAR_PX, mid - 1 - bh, bw, bh);
        }
      }
      ctx.fillStyle = colors.in;
      for (let c = 0; c < cols; c++) {
        if (down[c] > 0) {
          const bh = Math.max(down[c] * half, 1.5);
          ctx.fillRect(c * BAR_PX, mid + 1, bw, bh);
        }
      }

      // time axis, relative to now
      ctx.fillStyle = colors.mute;
      ctx.font = `${0.8 * rem}px "B612 Mono", monospace`;
      ctx.textBaseline = "middle";
      for (let s = 0; s <= win; s += TICK_S) {
        const x = w - (s / win) * w;
        ctx.fillRect(x - 0.5, bottom, 1, rem * 0.35);
        ctx.textAlign = s === 0 ? "right" : s === win ? "left" : "center";
        ctx.fillText(s === 0 ? "now" : `−${s} s`, s === 0 ? x - 2 : x, bottom + axisH * 0.62);
      }

      // pins: the observer's guess on the load it was made from
      let lastRight = -Infinity;
      let row = 0;
      for (const s of ss) {
        const pred = s.final ?? s.early;
        if (!pred || !Number.isFinite(s.start_t)) continue;
        const x = Math.max(X(s.start_t), 0);
        if (x > w) continue;
        const isFinal = !!s.final;
        const label = pred.unknown ? "UNKNOWN" : pred.top3[0].label.toUpperCase();
        const conf = pred.unknown ? "" : ` ${Math.round(pred.top3[0].p * 100)}%`;
        const closing = s.truth?.kind === "close"; // the demo browser closing: not a page load
        const mark =
          isFinal && s.truth && !closing && !pred.unknown ? (s.truth.label === pred.top3[0].label ? " ✓" : " ✗") : "";
        const text = `${closing ? "browser close · " : isFinal ? "" : "early · "}${label}${conf}${mark}`;
        ctx.font = `600 ${1.2 * rem}px "Barlow Condensed", sans-serif`;
        const tw = ctx.measureText(text).width + rem * 0.9;
        row = x < lastRight + 6 ? (row + 1) % 2 : 0;
        const y = rem * 0.2 + row * rem * 1.15;
        const bx = Math.min(x, w - tw);
        if (X(s.start_t) + tw < 0) continue;
        ctx.fillStyle = colors.pinBg;
        ctx.fillRect(bx, y, tw, rem * 1.7);
        ctx.strokeStyle = pred.unknown ? colors.mute : colors.chalk;
        ctx.lineWidth = isFinal ? 1.5 : 1;
        ctx.setLineDash(isFinal ? [] : [4, 3]);
        ctx.strokeRect(bx + 0.5, y + 0.5, tw - 1, rem * 1.7 - 1);
        ctx.setLineDash([]);
        ctx.fillStyle = pred.unknown ? colors.mute : colors.chalk;
        ctx.textAlign = "left";
        ctx.textBaseline = "middle";
        ctx.fillText(text, bx + rem * 0.45, y + rem * 0.9);
        lastRight = bx + tw;
      }
    };
    raf = requestAnimationFrame(draw);
    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
    };
  }, []);

  return (
    <section className="wave panel" aria-label="Encrypted packet waveform">
      <header className="wave-head">
        <h2>Encrypted packets on the tunnel link</h2>
        <span className="sub">last {windowS} s · bar height = packet length (full bar = {MAX_LEN} B) · shaded = one page load</span>
        {source === "replay" && <span className="wave-replay-tag">REPLAY · virtual time</span>}
      </header>
      <canvas ref={canvasRef} className="wave-canvas" role="img"
        aria-label="Packets on the tunnel link over the last seconds: outgoing above the line, incoming below, height is packet size" />
      <div className="wave-key wave-key-out"><span aria-hidden>▲</span> outgoing · to the exit</div>
      <div className="wave-key wave-key-in"><span aria-hidden>▼</span> incoming · from the exit</div>
      <div ref={quietRef} className="wave-quiet" hidden>
        Quiet tunnel: no packets in the last {windowS} s
      </div>
      {!connected && (
        <div className="wave-down">
          <strong>Observer disconnected</strong>
          <span>No packets reach the console. It reconnects on its own; check the health bar.</span>
        </div>
      )}
    </section>
  );
}
