"""The two-ended encrypted tunnel: framing, the client (SOCKS5 + stream mux), the exit,
the shaper and its policies (Mode 0/1/2), the control API and certificate helpers.

Import rules: may import `common`. Must not import `capture`, `observer`, `features`, `models`,
`collector`, `eval` or `console`: the tunnel knows nothing about the attacker.
"""
