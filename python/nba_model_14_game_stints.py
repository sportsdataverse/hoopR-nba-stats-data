"""Stage 14 — NBA player stints, lineup units and on/off per game (from the published releases).

Thin numbered entry over ``nba_model_publish game-stints``; args forward verbatim (injects the ``game-stints`` subcommand).
Never calls stats.nba.com; publishes to ``nba_game_stints`` / ``nba_game_units`` / ``nba_game_on_off`` only with ``--publish``.
Usage::

    python -m nba_model_14_game_stints --seasons 2026 --out build_out/nba_game_stints --dry-run
    NBA_MODELS_ARGS="--seasons 2026 --out build_out/nba_game_stints --dry-run" scripts/nba_models.sh 14
"""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    from nba_model_publish.cli import main as _main

    argv = list(argv) if argv is not None else sys.argv[1:]
    return _main(["game-stints", *argv])


if __name__ == "__main__":
    raise SystemExit(main())
