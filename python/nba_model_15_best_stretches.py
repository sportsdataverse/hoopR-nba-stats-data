"""Stage 15: every NBA player rated over one to five straight seasons (from the published releases).

Thin numbered entry over ``nba_model_publish best-stretches``; args forward verbatim (injects the ``best-stretches`` subcommand).
Never calls stats.nba.com; publishes to ``nba_best_stretches`` only with ``--publish``.
Usage::

    python -m nba_model_15_best_stretches --inputs build_out/inputs --out build_out --dry-run
"""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    from nba_model_publish.cli import main as _main

    argv = list(argv) if argv is not None else sys.argv[1:]
    return _main(["best-stretches", *argv])


if __name__ == "__main__":
    raise SystemExit(main())
