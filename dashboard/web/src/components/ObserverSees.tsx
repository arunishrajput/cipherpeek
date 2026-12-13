// "What the observer sees" (FR-UI5, THREAT_MODEL §1, §4): the three fields it actually gets, live,
// and the fields an eavesdropper on plain HTTPS would also have, struck out. Nothing in this
// panel comes from anywhere but the observer's own (t, direction, length) stream.

import { useEffect, useState } from "react";
import { int } from "../lib/format";
import { store } from "../lib/store";
import type { Event } from "../lib/types";

const REFRESH_MS = 250; // readable, not a blur

// What an eavesdropper on plain HTTPS would also get. Here all of it is inside the tunnel.
const HIDDEN = [
  { field: "DNS query", why: "resolved at the exit, inside the tunnel" },
  { field: "TLS SNI", why: "the site's own handshake is inside the tunnel" },
  { field: "Site IP", why: "only the exit knows it" },
  { field: "URL · headers", why: "encrypted inside the tunnel" },
  { field: "Payload", why: "encrypted; the capture never even copies it (snaplen 96)" },
];

function rel(dt: number): string {
  return `${dt < 0 ? "−" : "+"}${Math.abs(dt).toFixed(3)} s`; // before the load started: negative
}

interface Props {
  rows: number;
  segStart: number | null; // start of the open (or last) page load, in the stream's clock
}

export function ObserverSees({ rows, segStart }: Props) {
  const [view, setView] = useState<{ events: Event[]; total: number }>({ events: [], total: 0 });

  useEffect(() => {
    const id = window.setInterval(() => {
      const pk = store.packets;
      setView({ events: pk.slice(-rows).reverse(), total: pk.length });
    }, REFRESH_MS);
    return () => window.clearInterval(id);
  }, [rows]);

  const base = segStart ?? (view.events.length ? view.events[view.events.length - 1][0] : 0);

  return (
    <section className="panel sees" aria-label="What the observer sees">
      <header className="panel-head">
        <h2>What the observer sees</h2>
        <p className="sub">Every packet on the encrypted tunnel link, reduced to three numbers.</p>
      </header>
      <table className="sees-table">
        <thead>
          <tr>
            <th scope="col">time</th>
            <th scope="col">direction</th>
            <th scope="col" className="num">length</th>
          </tr>
        </thead>
        <tbody>
          {Array.from({ length: rows }, (_, i) => {
            const e = view.events[i];
            if (!e) return (
              <tr key={i} className="empty-row"><td>—</td><td>—</td><td className="num">—</td></tr>
            );
            const out = e[1] > 0;
            return (
              <tr key={i}>
                <td>{rel(e[0] - base)}</td>
                <td className={out ? "dir-out" : "dir-in"}>{out ? "▲ out" : "▼ in"}</td>
                <td className="num">{e[2]} B</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="sees-count">{int(view.total)} packets buffered · time counts from the start of the page load</p>
      <div className="hidden-fields" aria-label="Fields hidden from the observer">
        <h3>Hidden from the observer</h3>
        <ul>
          {HIDDEN.map((h) => (
            <li key={h.field} title={h.why}>
              <span className="struck">{h.field}</span>
              <span className="redact" aria-hidden />
            </li>
          ))}
        </ul>
        <p className="why">All encrypted inside the tunnel: no DNS, no SNI, no addresses, no content.</p>
      </div>
    </section>
  );
}
