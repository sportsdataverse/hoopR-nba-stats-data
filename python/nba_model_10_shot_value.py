"""Stage 10 — NBA shot value (bundled shot-make booster over the committed shots tree; talent + selection).

Thin numbered entry over ``nba_model_publish shot-value``; args forward verbatim (injects the ``shot-value`` subcommand).
Offline (committed trees / raw store only); publishes to ``nba_shot_value`` only with ``--publish``.
Usage::

    python -m nba_model_10_shot_value --seasons 2025 --out build_out/nba_shot_value --dry-run
    scripts/nba_models.sh 10
"""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    from nba_model_publish.cli import main as _main

    argv = list(argv) if argv is not None else sys.argv[1:]
    return _main(["shot-value", *argv])


if __name__ == "__main__":
    raise SystemExit(main())
