import results from "../data/results.json";
import traceFile from "../data/traces.json";

// Every number on screen comes from results.json, which scripts/extract.py reads from the project's
// results/**.json (with the JSON pointer of each value). Nothing here is typed in by hand.
type Entry = { value: unknown; source: string; label: string };
const values = results.values as Record<string, Entry>;

const entry = (key: string): Entry => {
  const e = values[key];
  if (!e) throw new Error(`results.json has no value "${key}"`);
  return e;
};

export const num = (key: string): number => entry(key).value as number;
export const list = <T,>(key: string): T => entry(key).value as T;
export const label = (key: string): string => entry(key).label;
/** "results/exp1/metrics.json" from "results/exp1/metrics.json#/results/rf/..." */
export const file = (key: string): string => entry(key).source.split("#")[0];

export const pct = (x: number, digits = 1): string => `${(x * 100).toFixed(digits)}%`;
export const signedPct = (x: number, digits = 1): string =>
  `${x >= 0 ? "+" : "−"}${Math.abs(x * 100).toFixed(digits)}%`;
export const thousands = (n: number): string => n.toLocaleString("en-US");

export type Packet = [number, number, number]; // [t seconds, direction (+1 out / -1 in), length bytes]
export type Trace = {
  site: string;
  mode_tag: string;
  round: string;
  slot: number;
  trace_id: string;
  n_packets: number;
  duration_s: number;
  packets: Packet[];
};
export const traces = traceFile.traces as unknown as Record<string, Trace>;
export const m2Set = traceFile.m2_set as string[];
export const MAX_LEN = 1448; // full-size packet on the tunnel link (dashboard: "full bar = 1448 B")
