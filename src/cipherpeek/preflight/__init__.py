"""Preflight (task 11.1, `make preflight`): is the demo ready to run? PASS/FAIL per check.

An operator-side tool. It checks the stack the way the demo uses it and drives the console like
the operator would (mode, attacker, one judge visit per mode, or one replayed trace). It reads the
observer's verdicts from the console's UI WebSocket and never changes what the observer sees.
"""
