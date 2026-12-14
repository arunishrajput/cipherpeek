import React, { useMemo } from "react";
import { C } from "../lib/theme";
import { MAX_LEN, type Packet } from "../lib/data";

type Bins = { up: number[]; down: number[] };

/** Max packet length per time bin and direction, normalised to 0..1 (the dashboard's seismograph). */
export const binTrace = (packets: Packet[], tMax: number, bins: number): Bins => {
  const up = new Array(bins).fill(0);
  const down = new Array(bins).fill(0);
  for (const [t, d, len] of packets) {
    if (t > tMax) continue;
    const i = Math.min(bins - 1, Math.floor((t / tMax) * bins));
    const v = len / MAX_LEN;
    if (d > 0) up[i] = Math.max(up[i], v);
    else down[i] = Math.max(down[i], v);
  }
  return { up, down };
};

type Props = {
  packets: Packet[];
  tMax: number;
  bins?: number;
  width: number;
  height: number;
  reveal?: number; // 0..1 of the time axis drawn
  morphTo?: Packet[];
  morph?: number; // 0..1
  outline?: number; // 0..1 silhouette draw-on
  outlineColor?: string;
  opacity?: number;
  baseline?: boolean;
  playhead?: boolean;
  upColor?: string;
  downColor?: string;
};

export const TraceBars: React.FC<Props> = ({
  packets,
  tMax,
  bins = 160,
  width,
  height,
  reveal = 1,
  morphTo,
  morph = 0,
  outline = 0,
  outlineColor = C.chalk,
  opacity = 1,
  baseline = true,
  playhead = true,
  upColor = C.amber,
  downColor = C.azure,
}) => {
  const a = useMemo(() => binTrace(packets, tMax, bins), [packets, tMax, bins]);
  const b = useMemo(() => (morphTo ? binTrace(morphTo, tMax, bins) : null), [morphTo, tMax, bins]);
  const mid = height / 2;
  const half = mid - 2;
  const step = width / bins;
  const bw = Math.max(1, step * 0.62);
  const lerp = (x: number, y: number) => x + (y - x) * morph;
  const up = a.up.map((v, i) => (b ? lerp(v, b.up[i]) : v));
  const down = a.down.map((v, i) => (b ? lerp(v, b.down[i]) : v));
  const shown = reveal * bins;

  const topPath = up.map((v, i) => `${i === 0 ? "M" : "L"}${(i + 0.5) * step},${mid - v * half}`).join(" ");
  const botPath = down.map((v, i) => `${i === 0 ? "M" : "L"}${(i + 0.5) * step},${mid + v * half}`).join(" ");

  return (
    <svg width={width} height={height} style={{ overflow: "visible", opacity }}>
      {baseline && <line x1={0} x2={width} y1={mid} y2={mid} stroke={C.rule} strokeWidth={1} />}
      {up.map((v, i) => {
        if (i >= shown) return null;
        const edge = Math.min(1, shown - i);
        const h = v * half;
        return h > 0.2 ? <rect key={`u${i}`} x={i * step} y={mid - h} width={bw} height={h} fill={upColor} opacity={edge} /> : null;
      })}
      {down.map((v, i) => {
        if (i >= shown) return null;
        const edge = Math.min(1, shown - i);
        const h = v * half;
        return h > 0.2 ? <rect key={`d${i}`} x={i * step} y={mid + 1} width={bw} height={h} fill={downColor} opacity={edge} /> : null;
      })}
      {outline > 0 && (
        <g fill="none" stroke={outlineColor} strokeWidth={1.8} strokeLinejoin="round" opacity={0.9} style={{ filter: `drop-shadow(0 0 5px ${outlineColor})` }}>
          <path d={topPath} pathLength={1} strokeDasharray="1" strokeDashoffset={1 - outline} />
          <path d={botPath} pathLength={1} strokeDasharray="1" strokeDashoffset={1 - outline} />
        </g>
      )}
      {playhead && reveal > 0 && reveal < 1 && (
        <line x1={shown * step} x2={shown * step} y1={4} y2={height - 4} stroke={C.chalk} strokeWidth={2} opacity={0.8} style={{ filter: `drop-shadow(0 0 8px ${C.chalk})` }} />
      )}
    </svg>
  );
};
