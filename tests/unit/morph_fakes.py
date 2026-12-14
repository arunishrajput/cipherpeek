"""Synthetic traces for the Mode 2 tests (test_morph, test_simulate)."""

import numpy as np
from hypothesis import strategies as st

from cipherpeek.common.schema import IN, OUT, TRACE_DTYPE
from cipherpeek.morph.build import TraceRec


def ev(rows: list[tuple[float, int, int]]) -> np.ndarray:
    return np.array(rows, dtype=TRACE_DTYPE)


@st.composite
def traces(draw: st.DrawFn, max_n: int = 60, span: float = 4.0) -> np.ndarray:
    n = draw(st.integers(1, max_n))
    t = sorted(draw(st.lists(st.floats(0, span), min_size=n, max_size=n)))
    t = [x - t[0] for x in t]
    d = draw(st.lists(st.sampled_from([OUT, IN]), min_size=n, max_size=n))
    length = draw(st.lists(st.integers(1, 1448), min_size=n, max_size=n))
    return ev(list(zip(t, d, length, strict=True)))


def toy_recs(seed: int = 0) -> list[TraceRec]:
    """4 sites x 3 rounds x 4 traces: small vs big, slow vs fast."""
    rng = np.random.default_rng(seed)
    recs = []
    shapes = {"tiny": (3, 2), "small": (6, 4), "mid": (30, 10), "big": (60, 30)}
    for site, (n_down, n_up) in shapes.items():
        for r in range(3):
            for i in range(4):
                rows = [(0.0, OUT, 300)]
                t = 0.05
                for _ in range(n_up):
                    t += rng.uniform(0.01, 0.1)
                    rows.append((t, OUT, int(rng.integers(100, 900))))
                    for _ in range(max(1, n_down // n_up)):
                        t += rng.uniform(0.001, 0.02)
                        rows.append((t, IN, 1448))
                recs.append(TraceRec(site, f"r0{r + 1}", f"{site}-{r}-{i}", ev(sorted(rows))))
    return recs


TOY_SETS = [["big", "mid"], ["small", "tiny"]]


def toy_book(delay_ms: int = 250, P: int = 2):  # noqa: N803
    """A K=2 book from `toy_recs` with the real design (configs/mode2.yaml)."""
    from cipherpeek.morph.build import build_book
    from cipherpeek.morph.config import load_mode2_design, make_params

    params = make_params(load_mode2_design(), K=2, P=P, delay_ms=delay_ms)
    return build_book(toy_recs(), [tuple(s) for s in TOY_SETS], params)


def toy_mode2(
    hosts: dict[str, str] | None = None,
    new_load_ms: int = 300,
    point: str = "toy",
    book=None,
):
    """A Mode 2 policy around `toy_book`. `hosts` maps a host to a toy site (destination routing);
    any other host is routed by the trie."""
    from cipherpeek.tunnel.config import Mode2LiveConfig, load_tunnel_config
    from cipherpeek.tunnel.policies.mode2 import Mode2Morphing

    cfg = load_tunnel_config()
    live = Mode2LiveConfig(
        points="mode2_points", books_dir="artifacts/mode2", new_load_ms=new_load_ms
    )
    return Mode2Morphing(
        point,
        book or toy_book(),
        "toybook0",
        TOY_SETS,
        hosts if hosts is not None else {"127.0.0.1": "tiny"},
        live,
        cfg.network.max_shaped_frame,
    )
