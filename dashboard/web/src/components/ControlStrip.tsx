// The control strip (FR-UI3): tunnel mode, the attacker the observer runs, its algorithm, and the
// source (live capture or a labelled replay). Every switch applies live; the observer applies a
// model swap from the next page load.

import { useEffect, useState } from "react";
import { api } from "../lib/api";
import type { Mode2Status, ModelPair, Status } from "../lib/types";

const MODES = [
  { mode: 0, name: "Off", later: "" },
  { mode: 1, name: "Padding", later: "Mode 1 (naive padding) is not available on this tunnel" },
  { mode: 2, name: "Morphing", later: "Mode 2 needs the template books (cipherpeek mode2 build)" },
];

interface Props {
  status: Status | null;
  model: ModelPair | null;
  replaySpeeds: number[];
  onError: (e: string | null) => void;
}

function Seg<T extends string | number>(props: {
  label: string;
  value: T | null;
  options: { value: T; text: string; disabled?: string }[];
  onPick: (v: T) => void;
}) {
  return (
    <div className="ctl" role="radiogroup" aria-label={props.label}>
      <span className="ctl-label">{props.label}</span>
      <div className="seg">
        {props.options.map((o) => (
          <button
            key={String(o.value)}
            type="button"
            role="radio"
            aria-checked={props.value === o.value}
            className={props.value === o.value ? "on" : ""}
            disabled={!!o.disabled}
            title={o.disabled || undefined}
            onClick={() => props.value !== o.value && props.onPick(o.value)}
          >
            {o.text}
          </button>
        ))}
      </div>
    </div>
  );
}

// Operator side only: which Mode 2 point is on and the template the current page load plays at
// each end. It never goes to the observer, whose panel shows only (t, direction, length).
function Mode2Line({ client, exit }: { client: Mode2Status | null; exit: Mode2Status | null }) {
  if (!client) return null;
  const c = client.current;
  const e = exit?.current ?? null;
  const cells = (x: typeof c) =>
    x ? `${x.cells.scheduled + x.cells.forced + x.cells.tail} cells (${x.cells.forced} forced, ${x.cells.tail} tail)` : "—";
  return (
    <p className="mode2-line" aria-label="Mode 2 (operator only)">
      <span className="ctl-label">Mode 2 · operator only</span>
      {` point ${client.point}`}
      {c && c.load > 0
        ? ` · load ${c.load}: template ${c.template ?? "—"} (${c.routed}${c.awaiting ? ", deciding" : ""})` +
          ` · client ${cells(c)}, exit ${cells(e)}` +
          ` · max hold ${Math.round(Math.max(c.max_delay_ms, e?.max_delay_ms ?? 0))} ms`
        : " · no page load yet"}
    </p>
  );
}

export function ControlStrip({ status, model, replaySpeeds, onError }: Props) {
  const [playlists, setPlaylists] = useState<string[]>([]);
  const [playlist, setPlaylist] = useState("");
  const [speed, setSpeed] = useState(replaySpeeds[0] ?? 1);
  const client = status?.client ?? null;
  const obs = status?.observer ?? null;
  const models = status?.models?.models ?? [];
  const mode = client?.mode ?? null;
  const replaying = obs?.source === "replay";

  useEffect(() => {
    api.playlists().then((r) => {
      if (r.ok && r.data) {
        setPlaylists(r.data);
        setPlaylist((p) => p || r.data![0] || "");
      }
    });
  }, [replaying]);

  const run = async (p: Promise<{ ok: boolean; error?: string }>) => {
    const r = await p;
    onError(r.ok ? null : r.error ?? "the switch failed");
  };

  const loaded = (tag: string, attacker: string) =>
    models.filter((m) => m.mode_tag === tag && m.attacker === attacker && m.loaded);
  const awareTag = client?.mode_tag ?? `m${mode ?? 0}`;
  const awareWhy =
    mode === 0
      ? "In Mode 0 the baseline attacker is already trained on this traffic"
      : `No defense-aware model for ${awareTag} is loaded yet`;
  const syncing = client !== null && !client.synced;
  const algos = model ? loaded(model.mode_tag, model.attacker).map((m) => m.algo) : [];

  return (
    <>
    <div className="controls" aria-label="Controls">
      <Seg
        label={syncing ? "Tunnel mode · exit syncing…" : "Tunnel mode"}
        value={mode}
        options={MODES.map((m) => ({
          value: m.mode,
          text: `${m.mode} · ${m.name}`,
          disabled: !client
            ? "The tunnel client is disconnected"
            : client.supported_modes.includes(m.mode)
              ? undefined
              : m.later || "Not available",
        }))}
        onPick={(v) => run(api.mode(v))}
      />
      <Seg
        label="Attacker"
        value={model?.attacker ?? null}
        options={[
          { value: "baseline", text: "Baseline", disabled: loaded("m0", "baseline").length ? undefined : "No baseline model is loaded" },
          { value: "aware", text: "Defense-aware", disabled: loaded(awareTag, "aware").length ? undefined : awareWhy },
        ]}
        onPick={(v) => run(api.attacker(v))}
      />
      <Seg
        label="Model"
        value={model?.algo ?? null}
        options={["rf", "xgb"].map((a) => ({
          value: a,
          text: a.toUpperCase(),
          disabled: algos.includes(a) ? undefined : "Not loaded for this attacker",
        }))}
        onPick={(v) => model && run(api.attacker(model.attacker, v))}
      />
      <div className="ctl ctl-source" aria-label="Source">
        <span className="ctl-label">Source</span>
        {replaying ? (
          <div className="source-row">
            <span className="replay-chip">
              REPLAY {obs?.replay ? `· trace ${(obs.replay.item ?? 0) + 1} of ${obs.replay.n_items} · ${obs.replay.speed}×` : ""}
              {obs?.replay?.finished ? " · finished" : ""}
            </span>
            <button type="button" className="ghost" onClick={() => run(api.source({ kind: "live" }))}>
              Back to live
            </button>
          </div>
        ) : (
          <div className="source-row">
            <span className="live-chip">LIVE</span>
            <select aria-label="Replay playlist" value={playlist} onChange={(e) => setPlaylist(e.target.value)} disabled={!playlists.length}>
              {playlists.length ? playlists.map((p) => <option key={p}>{p}</option>) : <option value="">no playlists</option>}
            </select>
            <select aria-label="Replay speed" value={speed} onChange={(e) => setSpeed(Number(e.target.value))}>
              {replaySpeeds.map((s) => (
                <option key={s} value={s}>{s}×</option>
              ))}
            </select>
            <button type="button" className="ghost" disabled={!playlist || !obs} onClick={() => run(api.source({ kind: "replay", playlist, speed }))}>
              Replay
            </button>
          </div>
        )}
      </div>
    </div>
    {client?.mode === 2 && <Mode2Line client={client.mode2} exit={status?.exit?.mode2 ?? null} />}
    </>
  );
}
