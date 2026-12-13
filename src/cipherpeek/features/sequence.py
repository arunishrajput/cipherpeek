"""Fixed-length sequence representation of one trace, for the DF-style 1D-CNN (stretch S1,
ARCHITECTURE §12).

Two channels over the first `SEQ_LEN` packets, zero-padded after the trace ends:
  0. direction (+1 / -1)
  1. direction * length / LENGTH_SCALE (signed size, ~[-1, 1] for MSS-sized packets)

Like the tabular extractor, it reads the 3-column trace array only (it never looks at `t`).
`SEQUENCE_VERSION` follows the same rule as FEATURE_VERSION: an algorithm number plus a hash of
the constants.
"""

import hashlib
import json

import numpy as np

from cipherpeek.common.tracestore import validate_trace

SEQUENCE_ALGO = 1
SEQ_LEN = 5000
LENGTH_SCALE = 1500.0
CHANNELS = ("direction", "signed_size")

_DIGEST = hashlib.sha256(
    json.dumps(
        {"seq_len": SEQ_LEN, "length_scale": LENGTH_SCALE, "channels": CHANNELS}, sort_keys=True
    ).encode()
).hexdigest()
SEQUENCE_VERSION = f"{SEQUENCE_ALGO}-{_DIGEST[:8]}"


def to_sequence(trace: np.ndarray) -> np.ndarray:
    """float32 array of shape (len(CHANNELS), SEQ_LEN)."""
    validate_trace(trace)
    k = min(len(trace), SEQ_LEN)
    d = trace["direction"][:k].astype(np.float32)
    seq = np.zeros((len(CHANNELS), SEQ_LEN), dtype=np.float32)
    seq[0, :k] = d
    seq[1, :k] = d * trace["length"][:k].astype(np.float32) / np.float32(LENGTH_SCALE)
    return seq
