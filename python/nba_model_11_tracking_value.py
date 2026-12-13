"""Stage 11 — NBA tracking value (six leaguedashptstats value-over-expected families).

Thin numbered entry over ``nba_model_publish tracking-value``; args forward verbatim (injects the ``tracking-value`` subcommand).
Offline (committed trees / raw store only); publishes to ``nba_tracking_value`` only with ``--publish``.
Usage::

    python -m nba_model_11_tracking_value --seasons 2025 --out build_out/nba_tracking_value --dry-run
    scripts/nba_models.sh 11
"""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    from nba_model_publish.cli import main as _main

    argv = list(argv) if argv is not None else sys.argv[1:]
    return _main(["tracking-value", *argv])


if __name__ == "__main__":
    raise SystemExit(main())
