// BO / TO gauges (FR-UI4, EXPERIMENTS §3.4): what the defense costs, measured on the current or
// last judge visit. Both read "—" until a page load has been measured (CLAUDE.md rule 2).

import { DASH, isNum, ms, signedPct } from "../lib/format";
import type { Status } from "../lib/types";

// The meter spans −25 % … +100 %, zero at 20 % of the track; values beyond pin to the ends.
const LO = -0.25;
const HI = 1;
const at = (v: number) => ((Math.min(Math.max(v, LO), HI) - LO) / (HI - LO)) * 100;

function Meter({ value }: { value: number | null }) {
  const zero = at(0);
  const x = isNum(value) ? at(value) : null;
  return (
    <span className="meter" aria-hidden>
      <span className="meter-zero" style={{ left: `${zero}%` }} />
      {x !== null && (
        <span className="meter-fill" style={{ left: `${Math.min(x, zero)}%`, width: `${Math.max(Math.abs(x - zero), 0.8)}%` }} />
      )}
    </span>
  );
}

export function Gauges({ status }: { status: Status | null }) {
  const g = status?.gauges;
  const clientDown = status !== null && status.client === null;
  const bo = g?.bo.value ?? null;
  const to = g?.to.value ?? null;
  return (
    <section className="panel gauges" aria-label="Overhead gauges">
      <div className="gauge">
        <div className="gauge-head">
          <h3>Bandwidth overhead</h3>
          <span className="gauge-val">{isNum(bo) ? signedPct(bo) : DASH}</span>
        </div>
        <Meter value={bo} />
        <p className="sub">
          {clientDown
            ? "the tunnel client is disconnected, so nothing can be measured"
            : isNum(bo)
            ? `${g!.bo.live ? "this page load, so far" : `last page load (${g!.bo.site_id})`} · extra bytes on the wire vs real data`
            : "measured on the next page load · extra bytes on the wire vs real data"}
        </p>
      </div>
      <div className="gauge">
        <div className="gauge-head">
          <h3>Time overhead</h3>
          <span className="gauge-val">{isNum(to) ? signedPct(to) : DASH}</span>
        </div>
        <Meter value={to} />
        <p className="sub">
          {isNum(to)
            ? `${g!.to.site_id}: ${ms(g!.to.page_load_ms)} vs Mode 0 median ${ms(g!.to.baseline_ms)}` +
              (g!.to.mode === 0
                ? ". Mode 0 adds no shaping, so this is only site/network variation"
                : ". Includes site/network variation, not only the defense")
            : g?.to.source
              ? "page-load time vs this site's Mode 0 median, after a visit"
              : "no Mode 0 baseline yet (cipherpeek eval baselines)"}
          {isNum(g?.to.shaping_delay_mean_ms ?? null)
            ? ` · shaping hold ${ms(g!.to.shaping_delay_mean_ms)} per frame on average`
            : ` · shaping delay ${ms(g?.to.shaping_delay_ms ?? null)}`}
        </p>
      </div>
    </section>
  );
}
