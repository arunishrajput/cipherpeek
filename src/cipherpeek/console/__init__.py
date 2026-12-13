"""The host-side dashboard backend (ARCHITECTURE §14): aggregates the observer, client and exit
APIs into one UI WebSocket, serves the built dashboard UI, forwards mode / attacker / source
switches, and launches judge visits in the shared browser launcher.

Import rules: may import `common` and `collector` (the shared launcher, its configs and the demo
visit). No other package may import it, and it reaches the stack only over the host-local HTTP /
WebSocket APIs, never handing the observer a label (tests/threat_model/test_console_label_free.py).
"""
