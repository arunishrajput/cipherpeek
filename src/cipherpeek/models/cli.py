"""`cipherpeek train` and `cipherpeek models list|check` (tasks 4.5, 4.6)."""

from typing import Annotated

import typer

from cipherpeek.models import registry
from cipherpeek.models.config import ALGOS, Algo, load_models_config
from cipherpeek.models.dataset import Selector
from cipherpeek.models.train import live_entries, train

models_app = typer.Typer(help="The model registry and the live mapping (configs/live.yaml).")


def train_command(
    env: Annotated[str, typer.Option(help="Environment tag of the traces (e.g. home-wifi).")],
    mode_tag: Annotated[str, typer.Option(help="Mode tag of the traces (e.g. m0).")],
    algo: Annotated[list[str] | None, typer.Option(help="Algorithm(s); default: all.")] = None,
    live: Annotated[
        bool, typer.Option(help="Update configs/live.yaml with the new models.")
    ] = True,
) -> None:
    """Train the open-world final + early models per algorithm and register them."""
    algos: list[Algo] = list(ALGOS) if not algo else [a for a in ALGOS if a in algo]
    if algo and len(algos) != len(set(algo)):
        raise typer.BadParameter(f"--algo must be among {ALGOS}")
    mcfg = load_models_config()
    selector = Selector(env=env, mode_tag=mode_tag, kinds=("monitored", "unmonitored"))
    metas = train(selector, algos, mcfg)
    for m in metas:
        ow = m["open_world"]
        f1 = ow["validation_at_threshold"]["f1"]
        typer.echo(
            f"{m['model_id']}: {len(m['classes'])} classes, {m['n_traces']} traces, "
            f"threshold {ow['threshold']:.4f} (validation F1 {f1:.4f})"
        )
    if live:
        cfg = registry.update_live_config(live_entries(metas))
        typer.echo(f"configs/live.yaml: {len(cfg.models)} entries")


def _running_segmenter_version() -> str:
    # The version the observer would run with (configs/observer.yaml), for the load check.
    from cipherpeek.observer.config import load_observer_config
    from cipherpeek.observer.segmenter import segmenter_version

    return segmenter_version(load_observer_config().segmenter)


@models_app.command("list")
def list_command() -> None:
    """List the registered models."""
    for m in registry.list_models():
        typer.echo(
            f"{m['model_id']}  {m['algo']}/{m['stage']}  n={m.get('truncate_n')}  "
            f"feature {m['versions']['feature']}  segmenter {m['versions']['segmenter']}"
        )


@models_app.command("check")
def check_command() -> None:
    """Load every model in configs/live.yaml with the version checks the live observer applies."""
    rows = registry.check_live(registry.load_live_config(), _running_segmenter_version())
    if not rows:
        raise typer.Exit("configs/live.yaml lists no models")
    for r in rows:
        typer.echo(
            f"OK {r['mode_tag']}/{r['attacker']}/{r['algo']}/{r['stage']}: {r['model_id']} "
            f"({r['n_classes']} classes, threshold {r['threshold']:.4f}, n {r['truncate_n']})"
        )
