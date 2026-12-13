// The observer's guess (FR-UI2): top-3 sites with confidence bars, early (provisional) or final,
// and the UNKNOWN state. Below it, the operator's ground truth, which the observer never gets.

import type { Seg } from "../lib/store";
import { int, ms } from "../lib/format";
import type { Prediction } from "../lib/types";

interface Props {
  seg: Seg | null; // the newest segment with a guess
  open: { seg_id: number; packets: number; closing: boolean } | null; // a segment the observer is reading now
  recent: Seg[]; // earlier page loads with a final guess, newest first
  loading: boolean; // a judge visit is loading a page right now
  minPackets: number | null; // shorter segments are dropped as noise (the segmenter's rule)
}

const RECENT = 4;

function shortVerdict(s: Seg): { text: string; mark: string; good: boolean | null } {
  const p = s.final!;
  const text = p.unknown ? "UNKNOWN" : `${p.top3[0].label} ${Math.round(p.top3[0].p * 100)}%`;
  if (!s.truth) return { text, mark: "", good: null };
  const right = s.truth.kind !== "monitored" ? p.unknown : !p.unknown && p.top3[0].label === s.truth.label;
  return { text, mark: `${right ? "✓" : "✗"} ${s.truth.label}`, good: right };
}

function unknownReason(p: Prediction): string {
  const top = p.top3[0];
  if (top && p.p_unmonitored > top.p)
    return `it looks most like background sites it wasn't trained to name (p ${p.p_unmonitored.toFixed(2)})`;
  return `no monitored site reached the confidence threshold τ = ${p.threshold.toFixed(2)}`;
}

function TruthLine({ seg, pred }: { seg: Seg; pred: Prediction }) {
  const t = seg.truth;
  if (!t) return null;
  const who = t.via === "visit" ? "Judge opened" : "Replayed trace was";
  let verdict = "";
  if (seg.final) {
    if (t.kind !== "monitored") verdict = pred.unknown ? "correct: not a monitored site" : "false alarm";
    else if (pred.unknown) verdict = "missed (unknown)";
    else verdict = pred.top3[0].label === t.label ? "match" : "wrong site";
  }
  const good = verdict === "match" || verdict.startsWith("correct");
  return (
    <p className="truth" title="Operator view: the console knows which site was opened. The observer never receives this.">
      <span className="truth-k">ground truth</span>
      <span>{who} <strong>{t.label}</strong>{t.kind !== "monitored" ? " (not monitored)" : ""}</span>
      {verdict && <span className={good ? "truth-ok" : "truth-bad"}>{good ? "✓" : "✗"} {verdict}</span>}
    </p>
  );
}

export function Verdict({ seg, open, recent, loading, minPackets }: Props) {
  const pred = seg?.final ?? seg?.early ?? null;
  const newer = !!open && (!seg || open.seg_id > seg.seg_id);
  // a few stray packets, or the demo browser's traffic after its page load, don't replace the last verdict
  const reading = newer && !open!.closing && (loading || !pred || open!.packets >= (minPackets ?? 0));
  const listening = newer && !reading;

  return (
    <section className="panel verdict" aria-label="The observer's guess">
      <header className="panel-head">
        <h2>The observer's guess</h2>
        {pred && !reading && (
          <span className={`stage stage-${pred.stage}`}>
            {pred.stage === "final" ? "FINAL" : "EARLY · provisional"}
          </span>
        )}
      </header>

      {reading && (
        <div className="reading" aria-live="polite">
          <span className="reading-dot" aria-hidden />
          <div>
            <p className="reading-big">Reading a page load…</p>
            <p className="sub">segment {open!.seg_id} · {int(open!.packets)} packets so far</p>
          </div>
        </div>
      )}

      {!reading && !pred && (
        <div className="verdict-empty">
          <p className="reading-big">Waiting for a page load</p>
          <p className="sub">Pick a site on the right. The observer makes an early guess while the page loads, then a final one when the load ends.</p>
        </div>
      )}

      {!reading && pred && seg && (
        <div className="verdict-body" aria-live="polite">
          {pred.unknown ? (
            <div className="name name-unknown">
              <span>UNKNOWN</span>
              <p className="sub">{unknownReason(pred)}</p>
            </div>
          ) : (
            <div className="name">
              <span>{pred.top3[0].label}</span>
              <em>{Math.round(pred.top3[0].p * 100)}%</em>
            </div>
          )}
          <ol className="bars" aria-label="Top three guesses">
            {pred.top3.map((g) => (
              <li key={g.label}>
                <span className="bar-label">{g.label}</span>
                <span className="bar-track">
                  <span className="bar-fill" style={{ width: `${Math.max(g.p * 100, 0.6)}%` }} />
                  <span className="bar-tau" style={{ left: `${pred.threshold * 100}%` }} title={`threshold τ ${pred.threshold.toFixed(2)}`} />
                </span>
                <span className="bar-val">{(g.p * 100).toFixed(1)}%</span>
              </li>
            ))}
          </ol>
          <p className="meta">
            {pred.algo.toUpperCase()} · {pred.attacker} attacker ({pred.mode_tag}) · {int(pred.n_packets)} packets ·
            τ {pred.threshold.toFixed(2)} · inference {ms(pred.latency_ms, 1)}
          </p>
          <TruthLine seg={seg} pred={pred} />
        </div>
      )}

      {listening && (
        <p className="listening">
          {open!.closing
            ? `Segment ${open!.seg_id} is the demo browser's traffic after the page load: late requests or closing (${int(open!.packets)} packets, not a page load)`
            : `Listening: segment ${open!.seg_id} has ${int(open!.packets)} packets`}
          {!open!.closing && minPackets ? ` (under ${minPackets} is dropped as noise)` : ""}
        </p>
      )}

      {recent.length > 0 && (
        <div className="recent">
          <h3>Recent page loads</h3>
          <ol>
            {recent.slice(0, RECENT).map((r) => {
              const v = shortVerdict(r);
              return (
                <li key={r.seg_id}>
                  <span className="recent-seg">seg {r.seg_id}</span>
                  <span className="recent-guess">{v.text}</span>
                  <span className={v.good === null ? "recent-truth" : v.good ? "truth-ok" : "truth-bad"}>
                    {v.mark || "no ground truth"}
                  </span>
                </li>
              );
            })}
          </ol>
        </div>
      )}
    </section>
  );
}
