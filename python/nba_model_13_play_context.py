"""Stage 13 — NBA play context (CTG-style team / player / lineup / shot tables).

Thin numbered entry over ``nba_model_publish play-context``; args forward verbatim (injects the ``play-context`` subcommand).
Offline (committed trees / raw store only); publishes to ``nba_play_context`` only with ``--publish``.
Usage::

    python -m nba_model_13_play_context --seasons 2025 --out build_out/nba_play_context --dry-run
    scripts/nba_models.sh 13
"""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    from nba_model_publish.cli import main as _main

    argv = list(argv) if argv is not None else sys.argv[1:]
    return _main(["play-context", *argv])


if __name__ == "__main__":
    raise SystemExit(main())
