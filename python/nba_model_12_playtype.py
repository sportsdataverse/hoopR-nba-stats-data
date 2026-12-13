"""Stage 12 — NBA play-type-adjusted team ratings (Synergy totals + schedule).

Thin numbered entry over ``nba_model_publish playtype``; args forward verbatim (injects the ``playtype`` subcommand).
Offline (committed trees / raw store only); publishes to ``nba_playtype`` only with ``--publish``.
Usage::

    python -m nba_model_12_playtype --seasons 2025 --out build_out/nba_playtype --dry-run
    scripts/nba_models.sh 12
"""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    from nba_model_publish.cli import main as _main

    argv = list(argv) if argv is not None else sys.argv[1:]
    return _main(["playtype", *argv])


if __name__ == "__main__":
    raise SystemExit(main())
