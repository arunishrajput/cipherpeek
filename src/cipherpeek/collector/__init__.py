"""Automated, clean-profile browsing through the tunnel to build labelled datasets:
the shared browser launcher, visits, quality checks, collection rounds, the leak check and packing.

Import rules: may import `common` and talk to the observer and client over their HTTP APIs.
`features`, `models` and `observer` must never import it.
"""
