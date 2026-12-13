"""Mode 2 design: Chameleon-inspired many-to-many morphing with radix-trie template synchronisation
(ADR-007, ARCHITECTURE §6.6).

- `config`: the design parameters (`configs/mode2.yaml`) plus the per-point knobs K, P, delay.
- `bursts`: traces as direction runs, per-slot bytes, demand under a delay budget, prefix symbols.
- `trie`: the radix trie over normalized direction prefixes and the seeded template draw.
- `engine`: one direction's slot schedule: cells filled first-in first-out with real bytes, forced
  cells for the delay budget, the regularized tail.
- `sets`, `build`: anonymity sets and template books from our own m0 traces (operator-side; they
  read labels). The tunnel (P9) and the simulator (`cipherpeek.eval.simulate`) use the books.

Operator-side only: the observer path never imports this package
(`tests/threat_model/test_import_boundaries.py`).
"""
