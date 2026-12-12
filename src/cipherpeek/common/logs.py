"""Process-wide logging setup. Level from the argument, else `CIPHERPEEK_LOG_LEVEL`, else INFO.

Operator-side services keep INFO lean: no hostnames, payloads or site addresses (CLAUDE.md, rule 1
and BUILD_PLAN P1 notes). Those appear at DEBUG at most.
"""

import logging
import os

LEVEL_ENV = "CIPHERPEEK_LOG_LEVEL"


def setup_logging(level: str | None = None) -> None:
    name = (level or os.environ.get(LEVEL_ENV) or "INFO").upper()
    logging.basicConfig(
        level=getattr(logging, name, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
