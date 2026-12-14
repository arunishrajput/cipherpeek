// The judge's site picker (FR-UI7): each button opens the site in a fresh browser through the
// tunnel (the same launcher that collected the training data). Background sites the observer was
// never trained to name are one menu away, to show the UNKNOWN answer.

import { useState } from "react";
import { api } from "../lib/api";
import { secs } from "../lib/format";
import type { Site, Visit } from "../lib/types";

const STAGE_TEXT: Record<Visit["stage"], string> = {
  queued: "Queued",
  starting: "Starting the browser (the first visit takes a few seconds longer)",
  waiting: "Waiting for a quiet tunnel",
  launching: "Opening a fresh browser",
  navigating: "Loading the page",
  loaded: "Page loaded. Waiting for the observer to cut the load",
  closing: "Closing the browser",
  done: "Done",
  error: "Visit failed",
};

interface Props {
  sites: Site[];
  visit: Visit | null;
  replaying: boolean;
  observerUp: boolean;
}

export function SitePicker({ sites, visit, replaying, observerUp }: Props) {
  const [error, setError] = useState<string | null>(null);
  const [background, setBackground] = useState("");
  const busy = !!visit && visit.stage !== "done" && visit.stage !== "error";
  const blocked = replaying ? "Switch the source to Live to open sites" : !observerUp ? "The observer is disconnected" : null;
  const monitored = sites.filter((s) => s.kind === "monitored");
  const others = sites.filter((s) => s.kind !== "monitored");

  const open = async (id: string) => {
    setError(null);
    const r = await api.visit(id);
    if (!r.ok) setError(r.error ?? "could not start the visit");
  };

  let line: string | null = null;
  if (visit) {
    line = STAGE_TEXT[visit.stage];
    if (visit.stage === "loaded" && visit.page_load_ms != null) line = `Loaded in ${secs(visit.page_load_ms / 1000)}. Waiting for the observer to cut the load`;
    if (visit.stage === "done" && visit.nav_error) line = `The page didn't load (${visit.nav_error})`;
    if (visit.stage === "error") line = `Visit failed: ${visit.error ?? "unknown error"}`;
  }

  return (
    <section className="panel picker" aria-label="Pick a site">
      <header className="panel-head">
        <h2>Pick a site</h2>
        <p className="sub">Opens it in a fresh browser through the tunnel.</p>
      </header>
      <div className="site-grid" role="group" aria-label="Monitored sites">
        {monitored.map((s) => (
          <button
            key={s.id}
            type="button"
            className={`site ${visit?.site_id === s.id && busy ? "site-active" : ""}`}
            disabled={busy || !!blocked}
            title={blocked ?? `Open ${s.id} (${s.group} group)`}
            onClick={() => open(s.id)}
          >
            {s.id}
          </button>
        ))}
      </div>
      <div className="bg-row">
        <label htmlFor="bg-site" className="sub">Not in the training set:</label>
        <select id="bg-site" value={background} onChange={(e) => setBackground(e.target.value)} disabled={busy || !!blocked}>
          <option value="">choose a background site…</option>
          {others.map((s) => (
            <option key={s.id} value={s.id}>{s.id}</option>
          ))}
        </select>
        <button type="button" className="ghost" disabled={!background || busy || !!blocked} onClick={() => open(background)}>
          Open
        </button>
      </div>
      <p className={`visit-line ${visit?.stage === "error" ? "visit-error" : ""}`} aria-live="polite">
        {blocked ?? error ?? (line ? <><strong>{visit!.site_id}</strong> · {line}</> : "No visit yet.")}
      </p>
    </section>
  );
}
