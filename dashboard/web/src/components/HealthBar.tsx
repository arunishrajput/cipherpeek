// Health bar: every component the demo depends on, with a word, not just a colour.

import type { Status } from "../lib/types";

const ORDER: [key: string, name: string][] = [
  ["client", "tunnel client"],
  ["exit", "exit"],
  ["observer", "observer"],
  ["capture", "capture"],
  ["models", "models"],
  ["browser", "browser"],
];

interface Props {
  status: Status | null;
  conn: "connecting" | "open" | "closed";
  view: "live" | "results";
  onView: (v: "live" | "results") => void;
}

export function HealthBar({ status, conn, view, onView }: Props) {
  return (
    <header className="topbar">
      <div className="brand">
        <span className="brand-mark" aria-hidden>
          <i /><i /><i /><i /><i />
        </span>
        <span className="brand-name">CipherPeek</span>
        <span className="brand-sub">observer console</span>
      </div>
      <ul className="health" aria-label="Component health">
        <li className={conn === "open" ? "h-ok" : "h-down"} title={conn === "open" ? "dashboard connected to the console" : "dashboard reconnecting to the console"}>
          <span className="h-dot" aria-hidden />console{conn === "open" ? "" : " · reconnecting"}
        </li>
        {ORDER.map(([k, name]) => {
          const h = status?.health[k];
          const ok = conn === "open" && !!h?.ok;
          return (
            <li key={k} className={ok ? "h-ok" : "h-down"} title={`${name}: ${h?.detail ?? "unknown"}`}>
              <span className="h-dot" aria-hidden />
              {name}
              {!ok && <span className="h-why"> · {conn !== "open" ? "unknown" : h?.detail ?? "unknown"}</span>}
            </li>
          );
        })}
      </ul>
      <nav className="views" aria-label="Views">
        <button type="button" className={view === "live" ? "on" : ""} aria-pressed={view === "live"} onClick={() => onView("live")}>Live</button>
        <button type="button" className={view === "results" ? "on" : ""} aria-pressed={view === "results"} onClick={() => onView("results")}>Results</button>
      </nav>
    </header>
  );
}
