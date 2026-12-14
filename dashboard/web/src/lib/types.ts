// Messages on the console's UI WebSocket (/ws) and REST answers (ARCHITECTURE §10, §14).
// Observer messages are forwarded unchanged; everything the observer sends is
// (t, direction, length) plus its own guesses. Ground truth (`truth`, `visit`) is operator-side.

export type Source = "live" | "replay";
export type Event = [t: number, direction: number, length: number];

export interface Guess {
  label: string;
  p: number;
}

export interface Prediction {
  type: "prediction";
  source: Source;
  seg_id: number;
  stage: "early" | "final";
  n_packets: number;
  top3: Guess[];
  unknown: boolean;
  p_unmonitored: number;
  threshold: number;
  model_id: string;
  mode_tag: string;
  attacker: string;
  algo: string;
  latency_ms: number;
  cutoff_lag_ms?: number | null;
}

export interface SegmentStart {
  type: "segment_start";
  source: Source;
  seg_id: number;
  t: number;
}

export interface SegmentEnd {
  type: "segment_end";
  source: Source;
  seg_id: number;
  kept: boolean;
  start_t: number;
  n_packets: number;
  bytes_out: number;
  bytes_in: number;
  duration_s: number;
  cap_hit: boolean;
  end_reason: string;
}

export interface TruthMsg {
  type: "truth";
  source: Source;
  seg_id: number;
  label: string;
  kind: string; // monitored | unmonitored | after (that visit's browser after its page load)
  via: "visit" | "replay";
  ref: string;
}

export interface ModelPair {
  mode_tag: string;
  attacker: string;
  algo: string;
}

export interface Health {
  ok: boolean;
  detail: string | null;
}

export interface Visit {
  visit_id: string;
  site_id: string;
  kind: string;
  stage: "queued" | "starting" | "waiting" | "launching" | "navigating" | "loaded" | "closing" | "done" | "error";
  t: number;
  page_load_ms?: number | null;
  http_status?: number | null;
  nav_error?: string | null;
  segment_closed?: boolean;
  error?: string;
  finished_at?: number;
}

export interface Gauge {
  value: number | null;
  site_id: string | null;
  source: string | null;
}

export interface ModelEntry {
  mode_tag: string;
  attacker: string;
  algo: string;
  loaded: boolean;
  active: boolean;
  error: string | null;
  final: { model_id: string; threshold: number } | null;
}

// Mode 2 (operator side only, never the observer's): the current page load at one tunnel end.
export interface Mode2Load {
  load: number;
  template: string | null; // a set-and-pool index ("s2p0"), or "global" before a trie decision
  routed: "destination" | "trie" | "tail";
  slot: number;
  plan_slots: number;
  awaiting: boolean;
  tail_on: boolean;
  cells: { scheduled: number; forced: number; tail: number };
  max_delay_ms: number;
}

export interface Mode2Status {
  point: string;
  loads: number;
  queued_frames: number;
  current: Mode2Load | null;
}

export interface Status {
  type: "status";
  t: number;
  health: Record<string, Health>;
  client: {
    mode: number;
    mode_tag: string; // m0, m1-<config_id>: what a defense-aware model must be trained on
    mode_exit: number | null;
    synced: boolean; // the exit acknowledged the client's mode
    supported_modes: number[];
    tunnel: string;
    connects: number;
    streams_active: number;
    counters: Record<string, number>;
    variants: { mode: number; config_id: string; mode_tag: string; point: string | null; default: boolean }[];
    mode2: Mode2Status | null;
  } | null;
  exit: { sessions_active: number; streams_active: number; mode2: Mode2Status | null } | null;
  observer: {
    source: Source;
    capturing: boolean;
    clock: number;
    clock_rate: number;
    idle_s: number | null;
    queue_drops: number | null;
    ws_dropped: number | null;
    segmenter: {
      version: string;
      state: string;
      current_packets: number;
      kept: number;
      discarded: number;
      idle_gap_s: number;
      min_packets: number;
    };
    replay: {
      n_items: number;
      speed: number;
      loop: boolean;
      running: boolean;
      finished: boolean;
      item: number | null;
    } | null;
    model: ModelPair | null;
    predictions: { early: number; final: number; errors: number } | null;
  } | null;
  models: { active: ModelPair | null; models: ModelEntry[] } | null;
  gauges: {
    bo: Gauge & { live: boolean };
    to: Gauge & {
      page_load_ms: number | null;
      baseline_ms: number | null;
      shaping_delay_ms: number | null; // summed over held frames, both ends
      shaping_delay_mean_ms: number | null; // per held frame (Mode 2)
      mode: number | null;
    };
  };
  visit: Visit | null;
  ui: { clients: number; thinned: number; dropped: number };
}

export interface Snapshot {
  type: "snapshot";
  source: Source | null;
  hello: { segmenter_version: string; model: ModelPair | null } | null;
  observer_link: { connected: boolean; error: string | null };
  packets: { source: Source | null; events: Event[]; thinned: number };
  recent: Array<SegmentStart | SegmentEnd | Prediction | TruthMsg | ReplayItem>;
  status: Status;
}

export interface ReplayItem {
  type: "replay_item";
  source: Source;
  item: number;
  n_items: number;
  loop: number;
  trace_id: string;
  t: number;
}

export type Incoming =
  | Snapshot
  | Status
  | Prediction
  | SegmentStart
  | SegmentEnd
  | TruthMsg
  | ReplayItem
  | { type: "packets"; source: Source; events: Event[]; thinned: number }
  | { type: "hello"; source: Source; segmenter_version: string; model: ModelPair | null }
  | ({ type: "model"; source: Source } & ModelPair)
  | { type: "source"; source: Source; kind: Source }
  | { type: "visit"; visit: Visit | null }
  | { type: "observer_link"; connected: boolean; error: string | null }
  | { type: "reset" };

export interface Site {
  id: string;
  kind: "monitored" | "unmonitored";
  group: string;
}

export interface UiConfig {
  waveform_window_s: number;
  observer_rows: number;
  replay_speeds: number[];
}

// An act preset (configs/demo.yaml, task 11.5).
export interface Act {
  id: string;
  label: string;
  title: string;
  mode: number;
  mode_tag: string;
  attacker: "baseline" | "aware";
  playlist: string;
}

export interface StateResponse {
  ui: UiConfig;
  sites: Site[];
  attackers: string[];
  acts: Act[];
  status: Status;
}

export interface ResultValue {
  label: string;
  format: "fixed3" | "pct" | "ms" | "int" | "count" | "text" | "yesno";
  value: number | string | boolean | null;
  plus_minus: number | null;
  of: number | null;
  source: string;
}

export interface ResultCard {
  id: string;
  title: string;
  source: string;
  exists: boolean;
  error: string | null;
  provenance: { label?: string; created_at?: string; git_sha?: string; n_traces?: number };
  values: ResultValue[];
  images: { path: string; url: string; exists: boolean }[];
}

// results/index.json (task 10.2), as served by GET /api/results/index (task 10.7).
export interface IndexFile {
  path: string;
  type: "json" | "figure";
  label: string | null;
  url: string | null;
  exists: boolean;
}

export interface IndexGroup {
  id: string;
  title: string;
  kind: "experiment" | "dataset" | "harness" | "live-check" | "environment";
  command: string;
  make_eval: boolean;
  compare: "exact" | "remeasured" | "none";
  label: string | null;
  primary: string | null;
  // data_hash / n_traces are per dataset in files that read several (e.g. the simulator check)
  provenance: { label?: string; created_at?: string; git_sha?: string; data_hash?: string | Record<string, string>; n_traces?: number | Record<string, number> };
  files: IndexFile[];
}

export interface ResultsIndex {
  counts: { groups: number; files: number; figures: number; regenerated_by_make_eval: number };
  groups: IndexGroup[];
}
