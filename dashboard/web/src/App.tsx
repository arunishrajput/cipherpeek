import { useEffect, useState } from "react";
import { Acts } from "./components/Acts";
import { ControlStrip } from "./components/ControlStrip";
import { Gauges } from "./components/Gauges";
import { HealthBar } from "./components/HealthBar";
import { ObserverSees } from "./components/ObserverSees";
import { Results } from "./components/Results";
import { SitePicker } from "./components/SitePicker";
import { Verdict } from "./components/Verdict";
import { Waveform } from "./components/Waveform";
import { api } from "./lib/api";
import { store, useConsole } from "./lib/store";
import type { StateResponse } from "./lib/types";

const STATE_RETRY_MS = 2000;

/** Packets of the open segment the dashboard has already received (the status lags ~0.5 s). */
function countSince(t0: number): number {
  const pk = store.packets;
  let n = 0;
  for (let i = pk.length - 1; i >= 0 && pk[i][0] >= t0; i--) n++;
  return n;
}

export function App() {
  const s = useConsole();
  const [cfg, setCfg] = useState<StateResponse | null>(null);
  const [view, setView] = useState<"live" | "results">("live");
  const [ctlError, setCtlError] = useState<string | null>(null);

  useEffect(() => {
    store.connect();
    let timer = 0;
    const load = () =>
      api.state().then((r) => {
        if (r.ok && r.data) setCfg(r.data);
        else timer = window.setTimeout(load, STATE_RETRY_MS);
      });
    load();
    return () => window.clearTimeout(timer);
  }, []);

  const status = s.status;
  const obs = status?.observer ?? null;
  const replaying = (obs?.source ?? s.source) === "replay";
  const observerUp = s.observerLink.connected && !!obs;
  const focus = s.segs.find((x) => x.seg_id === s.focusSeg) ?? null;
  const openStart = s.segs.find((x) => x.seg_id === s.openSeg)?.start_t;
  const seen = openStart !== undefined && Number.isFinite(openStart) ? countSince(openStart) : 0;
  const openSeg = s.segs.find((x) => x.seg_id === s.openSeg);
  const open =
    s.openSeg !== null
      ? {
          seg_id: s.openSeg,
          packets: Math.max(obs?.segmenter.current_packets ?? 0, seen),
          closing: openSeg?.truth?.kind === "after",
        }
      : null;
  const recent = [...s.segs].reverse().filter((x) => x.final && x.seg_id !== s.focusSeg && x.truth?.kind !== "after");
  const segStart = [openSeg?.start_t, focus?.start_t].find((t) => t !== undefined && Number.isFinite(t)) ?? null;
  const ui = cfg?.ui ?? { waveform_window_s: 30, observer_rows: 7, replay_speeds: [1] };

  return (
    <div className={`app ${replaying ? "is-replay" : ""}`}>
      {replaying && (
        <div className="replay-banner" role="status">
          <strong>REPLAY</strong>
          <span>Recorded traces played through the same observer pipeline. This is not live traffic.</span>
          {obs?.replay && (
            <span className="replay-pos">
              trace {(obs.replay.item ?? 0) + 1} of {obs.replay.n_items} · {obs.replay.speed}×{obs.replay.finished ? " · finished" : ""}
            </span>
          )}
        </div>
      )}
      <HealthBar status={status} conn={s.conn} view={view} onView={setView} />
      {view === "results" ? (
        <Results />
      ) : (
        <main className="live">
          <div className="ctl-wrap">
            <Acts acts={cfg?.acts ?? []} status={status} model={s.model} visit={s.visit} onError={setCtlError} />
            <ControlStrip status={status} model={s.model} replaySpeeds={ui.replay_speeds} onError={setCtlError} />
            {ctlError && (
              <p className="ctl-error" role="alert">
                {ctlError} <button type="button" className="ghost" onClick={() => setCtlError(null)}>Dismiss</button>
              </p>
            )}
          </div>
          <Waveform windowS={ui.waveform_window_s} segs={s.segs} openSeg={s.openSeg} source={s.source} connected={s.observerLink.connected} />
          <div className="lower">
            <ObserverSees rows={ui.observer_rows} segStart={segStart} />
            <Verdict
              seg={focus}
              open={open}
              recent={recent}
              loading={!!s.visit && ["waiting", "launching", "navigating", "loaded"].includes(s.visit.stage)}
              minPackets={obs?.segmenter.min_packets ?? null}
            />
            <div className="right">
              <SitePicker sites={cfg?.sites ?? []} visit={s.visit} replaying={replaying} observerUp={observerUp} />
              <Gauges status={status} />
            </div>
          </div>
        </main>
      )}
    </div>
  );
}
