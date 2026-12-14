// One connection to the console's UI WebSocket, one store. Packets live in a mutable buffer
// (read by the waveform's animation frame and the observer panel's slow timer) so React only
// re-renders on events: status (~2 Hz), segments, predictions, truths, visits.

import { useSyncExternalStore } from "react";
import type {
  Event,
  Incoming,
  ModelPair,
  Prediction,
  ReplayItem,
  SegmentEnd,
  SegmentStart,
  Snapshot,
  Source,
  Status,
  TruthMsg,
  Visit,
} from "./types";

export interface Seg {
  seg_id: number;
  start_t: number;
  end_t?: number;
  kept?: boolean;
  n_packets?: number;
  bytes_out?: number;
  bytes_in?: number;
  end_reason?: string;
  cap_hit?: boolean;
  early?: Prediction;
  final?: Prediction;
  truth?: TruthMsg;
}

export interface UiState {
  conn: "connecting" | "open" | "closed";
  observerLink: { connected: boolean; error: string | null };
  source: Source | null;
  status: Status | null;
  segs: Seg[];
  openSeg: number | null;
  focusSeg: number | null; // the newest segment the observer has guessed
  model: ModelPair | null;
  replayItem: ReplayItem | null;
  visit: Visit | null;
  thinned: number;
  statusAt: number; // performance.now() of the last status
}

const KEEP_SEGS = 20;
const KEEP_EVENTS_S = 40; // a little more than the widest waveform window
const RECONNECT_MIN_MS = 500;
const RECONNECT_MAX_MS = 5000;

const initial: UiState = {
  conn: "connecting",
  observerLink: { connected: false, error: "connecting" },
  source: null,
  status: null,
  segs: [],
  openSeg: null,
  focusSeg: null,
  model: null,
  replayItem: null,
  visit: null,
  thinned: 0,
  statusAt: 0,
};

export class ConsoleStore {
  state: UiState = initial;
  /** Packets in the current source's time base, oldest first. */
  packets: Event[] = [];
  private listeners = new Set<() => void>();
  private ws: WebSocket | null = null;
  private backoff = RECONNECT_MIN_MS;
  private anchor = { clock: 0, rate: 0, wall: 0 };
  private edgeShown = 0;

  subscribe = (fn: () => void): (() => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };

  getState = (): UiState => this.state;

  private set(patch: Partial<UiState>): void {
    this.state = { ...this.state, ...patch };
    for (const fn of this.listeners) fn();
  }

  connect(): void {
    if (this.ws && this.ws.readyState <= WebSocket.OPEN) return; // one connection per page
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws`);
    this.ws = ws;
    ws.onopen = () => {
      this.backoff = RECONNECT_MIN_MS;
      this.set({ conn: "open" });
    };
    ws.onmessage = (e) => this.handle(JSON.parse(e.data as string) as Incoming);
    ws.onclose = () => {
      this.set({ conn: "closed" });
      window.setTimeout(() => this.connect(), this.backoff);
      this.backoff = Math.min(this.backoff * 2, RECONNECT_MAX_MS);
    };
  }

  /** The right edge of the waveform, in the stream's own clock (epoch live, virtual replay). */
  edge(nowMs: number): number {
    const a = this.anchor;
    let e = a.wall ? a.clock + ((nowMs - a.wall) / 1000) * a.rate : 0;
    const last = this.packets.length ? this.packets[this.packets.length - 1][0] : 0;
    e = Math.max(e, last);
    if (e < this.edgeShown && this.edgeShown - e < 5) e = this.edgeShown; // never step back
    this.edgeShown = e;
    return e;
  }

  private resetStream(source: Source | null): void {
    this.packets = [];
    this.edgeShown = 0;
    this.anchor = { clock: 0, rate: 0, wall: 0 };
    this.set({ source, segs: [], openSeg: null, focusSeg: null, replayItem: null });
  }

  private addPackets(events: Event[]): void {
    if (!events.length) return;
    this.packets.push(...events);
    const horizon = events[events.length - 1][0] - KEEP_EVENTS_S;
    let drop = 0;
    while (drop < this.packets.length && this.packets[drop][0] < horizon) drop++;
    if (drop) this.packets.splice(0, drop);
  }

  private upsertSeg(seg_id: number, patch: Partial<Seg>): Seg[] {
    const segs = this.state.segs.slice();
    const i = segs.findIndex((s) => s.seg_id === seg_id);
    if (i >= 0) segs[i] = { ...segs[i], ...patch };
    else segs.push({ seg_id, start_t: Number.NaN, ...patch }); // replay time can start at 0.0
    segs.sort((a, b) => a.seg_id - b.seg_id);
    return segs.slice(-KEEP_SEGS);
  }

  private onStatus(s: Status): void {
    const o = s.observer;
    if (o) this.anchor = { clock: o.clock, rate: o.clock_rate, wall: performance.now() };
    this.set({ status: s, visit: s.visit, statusAt: performance.now(), model: o?.model ?? this.state.model });
  }

  private onSegmentMsg(m: SegmentStart | SegmentEnd | Prediction | TruthMsg | ReplayItem): void {
    switch (m.type) {
      case "segment_start":
        this.set({ segs: this.upsertSeg(m.seg_id, { start_t: m.t }), openSeg: m.seg_id });
        break;
      case "segment_end":
        this.set({
          segs: this.upsertSeg(m.seg_id, {
            start_t: m.start_t,
            end_t: m.start_t + m.duration_s,
            kept: m.kept,
            n_packets: m.n_packets,
            bytes_out: m.bytes_out,
            bytes_in: m.bytes_in,
            end_reason: m.end_reason,
            cap_hit: m.cap_hit,
          }),
          openSeg: this.state.openSeg === m.seg_id ? null : this.state.openSeg,
        });
        break;
      case "prediction": {
        // The demo browser's traffic after its page load (a site's late requests, the close
        // burst) can be long enough to be classified, but it is not a page load: it never takes
        // the verdict panel from the page it followed.
        const closing = this.state.segs.find((x) => x.seg_id === m.seg_id)?.truth?.kind === "after";
        this.set({
          segs: this.upsertSeg(m.seg_id, { [m.stage]: m }),
          ...(closing ? {} : { focusSeg: m.seg_id }),
        });
        break;
      }
      case "truth":
        this.set({ segs: this.upsertSeg(m.seg_id, { truth: m }) });
        break;
      case "replay_item":
        this.set({ replayItem: m });
        break;
    }
  }

  private handle(m: Incoming): void {
    switch (m.type) {
      case "snapshot":
        this.loadSnapshot(m);
        break;
      case "packets":
        if (m.source !== this.state.source) this.resetStream(m.source);
        this.addPackets(m.events);
        if (m.thinned) this.set({ thinned: this.state.thinned + m.thinned });
        break;
      case "status":
        this.onStatus(m);
        break;
      case "hello":
        if (m.source !== this.state.source) this.resetStream(m.source);
        this.set({ model: m.model });
        break;
      case "source":
        this.resetStream(m.kind);
        break;
      case "model":
        this.set({ model: { mode_tag: m.mode_tag, attacker: m.attacker, algo: m.algo } });
        break;
      case "visit":
        this.set({ visit: m.visit });
        break;
      case "observer_link":
        this.set({ observerLink: { connected: m.connected, error: m.error } });
        break;
      case "reset": // the kiosk's reset (task 11.5): an empty dashboard for the next judge
        this.resetStream(this.state.source);
        this.set({ visit: null });
        break;
      default:
        this.onSegmentMsg(m);
    }
  }

  private loadSnapshot(s: Snapshot): void {
    this.resetStream(s.source);
    this.addPackets(s.packets.events);
    this.set({ observerLink: s.observer_link, model: s.hello?.model ?? null, thinned: s.packets.thinned });
    for (const m of s.recent) this.onSegmentMsg(m);
    this.onStatus(s.status);
  }
}

export const store = new ConsoleStore();

export function useConsole(): UiState {
  return useSyncExternalStore(store.subscribe, store.getState);
}
