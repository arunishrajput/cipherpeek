"""The passive observer: streaming segmenter, live and replay sources, the inference
pipeline and the observer API/WebSocket.

It handles only (t, direction, length). Import rules: may import `common`, `capture`, `features`
and `models`. Must never import `tunnel`, `collector` or `console` (enforced by
tests/threat_model/test_import_boundaries.py).
"""
