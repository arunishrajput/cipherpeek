// Act presets + reset (task 11.5, configs/demo.yaml). One click sets an act's tunnel mode and
// attacker; while replaying, it plays that act's recorded playlist against the act's attacker
// instead. Reset returns to the Act 1 start and clears the dashboard for the next judge.

import { useState } from "react";
import { api } from "../lib/api";
import type { Act, ModelPair, Status, Visit } from "../lib/types";

interface Props {
  acts: Act[];
  status: Status | null;
  model: ModelPair | null;
  visit: Visit | null;
  onError: (e: string | null) => void;
}

export function Acts({ acts, status, model, visit, onError }: Props) {
  const [picked, setPicked] = useState<string | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  const client = status?.client ?? null;
  const replaying = status?.observer?.source === "replay";
  const busy = !!visit && visit.stage !== "done" && visit.stage !== "error";
  const blocked = busy
    ? "Wait for the running visit's final verdict"
    : !status?.observer
      ? "The observer is unreachable"
      : !replaying && !client
        ? "The tunnel client is unreachable"
        : pending
          ? "Switching…"
          : null;

  // In replay the tunnel mode doesn't matter: the act is its model (2a and 3a share the baseline
  // model, so the act clicked last wins). Live, the tunnel mode and the attacker must both match.
  const matches = (a: Act) =>
    replaying
      ? model?.attacker === a.attacker && model.mode_tag === (a.attacker === "baseline" ? "m0" : a.mode_tag)
      : client?.mode === a.mode && model?.attacker === a.attacker;
  const current = acts.find((a) => a.id === picked && matches(a)) ?? acts.find(matches) ?? null;

  const go = async (key: string, call: () => Promise<{ ok: boolean; error?: string }>, after: string | null) => {
    setPending(key);
    const r = await call();
    setPending(null);
    if (r.ok) setPicked(after);
    onError(r.ok ? null : r.error ?? "the switch failed");
  };

  if (!acts.length) return null;
  return (
    <div className="acts" role="group" aria-label="Act presets">
      <span className="ctl-label">{replaying ? "Act · replay" : "Act"}</span>
      {acts.map((a) => (
        <button
          key={a.id}
          type="button"
          className={`act ${current?.id === a.id ? "on" : ""}`}
          aria-pressed={current?.id === a.id}
          disabled={!!blocked}
          title={blocked ?? (replaying ? `Replay ${a.playlist} against this attacker` : `Mode ${a.mode}, ${a.attacker} attacker`)}
          onClick={() => go(a.id, () => api.act(a.id), a.id)}
        >
          <span className="act-label">{a.label}</span>
          <span className="act-title">{a.title}</span>
        </button>
      ))}
      <button
        type="button"
        className="ghost act-reset"
        disabled={busy || pending !== null}
        title={busy ? "Wait for the running visit's final verdict" : "Live source, Mode 0, baseline attacker; clears the screen"}
        onClick={() => go("reset", api.reset, null)}
      >
        Reset for the next judge
      </button>
    </div>
  );
}
