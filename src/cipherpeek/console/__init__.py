"""The host-side dashboard backend: aggregates the observer, client and exit APIs, serves the
built dashboard UI, switches modes and attackers, and launches judge visits.

Import rules: may import `common` and the collector's shared browser launcher. No other package
may import it.
"""
