// REST calls to the console. Errors come back as text for the UI to show, never thrown at React.

import type { ResultCard, ResultsIndex, StateResponse } from "./types";

export interface Answer<T> {
  ok: boolean;
  status: number;
  data?: T;
  error?: string;
}

async function call<T>(method: string, url: string, body?: unknown): Promise<Answer<T>> {
  try {
    const r = await fetch(url, {
      method,
      headers: body === undefined ? undefined : { "content-type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const payload = await r.json().catch(() => ({}));
    if (!r.ok) {
      const d = (payload as { detail?: unknown }).detail;
      return { ok: false, status: r.status, error: typeof d === "string" ? d : `HTTP ${r.status}` };
    }
    return { ok: true, status: r.status, data: payload as T };
  } catch {
    return { ok: false, status: 0, error: "the console is unreachable" };
  }
}

export const api = {
  state: () => call<StateResponse>("GET", "/api/state"),
  playlists: () => call<string[]>("GET", "/api/playlists"),
  results: () => call<ResultCard[]>("GET", "/api/results"),
  resultsIndex: () => call<ResultsIndex>("GET", "/api/results/index"),
  visit: (site_id: string) => call<{ visit_id: string }>("POST", "/api/visit", { site_id }),
  mode: (mode: number) => call<{ mode: number }>("POST", "/api/mode", { mode }),
  attacker: (attacker: string, algo?: string) =>
    call<unknown>("POST", "/api/attacker", algo ? { attacker, algo } : { attacker }),
  act: (act_id: string, speed?: number) =>
    call<unknown>("POST", "/api/act", speed ? { act_id, speed } : { act_id }),
  reset: () => call<unknown>("POST", "/api/reset"),
  source: (body: { kind: "live" } | { kind: "replay"; playlist: string; speed?: number; loop?: boolean }) =>
    call<unknown>("POST", "/api/source", body),
};
