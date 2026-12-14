// The results view (FR-UI6): key numbers read from results/ by the console, each with the file (and
// JSON pointer) it came from and its provenance label; then every figure from results/index.json.

import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { resultValue } from "../lib/format";
import type { ResultCard, ResultsIndex } from "../lib/types";
import { FigureIndex } from "./FigureIndex";

export function Results() {
  const [cards, setCards] = useState<ResultCard[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [zoom, setZoom] = useState<string | null>(null);
  const [index, setIndex] = useState<ResultsIndex | null>(null);
  const [indexError, setIndexError] = useState<string | null>(null);

  useEffect(() => {
    api.results().then((r) => (r.ok ? setCards(r.data ?? []) : setError(r.error ?? "unavailable")));
    api.resultsIndex().then((r) => (r.ok && r.data ? setIndex(r.data) : setIndexError(r.error ?? "unavailable")));
  }, []);

  useEffect(() => {
    if (!zoom) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setZoom(null);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [zoom]);

  if (error) return <main className="results"><p className="visit-error">Results unavailable: {error}</p></main>;
  if (!cards) return <main className="results"><p className="sub">Loading results…</p></main>;

  return (
    <main className="results">
      <header className="results-head">
        <h1>Measured results</h1>
        <p className="sub">Every number below is read from a file in <code>results/</code> right now. Hover a value for its exact source.</p>
      </header>
      <div className="cards">
        {cards.map((c) => (
          <article key={c.id} className="panel card">
            <header className="card-head">
              <h2>{c.title}</h2>
              {c.provenance.label && <span className={`prov prov-${c.provenance.label.toLowerCase()}`}>{c.provenance.label}</span>}
            </header>
            <dl className="card-values">
              {c.values.map((v) => (
                <div key={v.label} title={v.source}>
                  <dt>{v.label}</dt>
                  <dd>{resultValue(v.format, v.value, v.plus_minus, v.of)}</dd>
                </div>
              ))}
            </dl>
            {c.images.filter((i) => i.exists).map((i) => (
              <button key={i.path} type="button" className="thumb" onClick={() => setZoom(i.url)} title={`${i.path} (click to enlarge)`}>
                <img src={i.url} alt={i.path} loading="lazy" />
              </button>
            ))}
            <footer className="card-src">
              <code>{c.source}</code>
              {c.provenance.created_at && <span> · {c.provenance.created_at.replace("T", " ").replace("+00:00", " UTC")}</span>}
              {c.provenance.git_sha && <span> · git {c.provenance.git_sha.slice(0, 7)}</span>}
              {!c.exists && <span className="visit-error"> · {c.error}</span>}
            </footer>
          </article>
        ))}
      </div>
      {index ? (
        <FigureIndex index={index} onZoom={setZoom} />
      ) : (
        indexError && <p className="sub figure-index">All figures: {indexError}</p>
      )}
      {zoom && (
        <div className="lightbox" role="dialog" aria-label="Figure" onClick={() => setZoom(null)}>
          <img src={zoom} alt="" />
          <p className="sub">{zoom.slice(1)} · click or press Esc to close</p>
        </div>
      )}
    </main>
  );
}
