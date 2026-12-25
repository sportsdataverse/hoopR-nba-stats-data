"""Stage 16: men's college seasons linked to the NBA draft and careers (from the published releases).

Thin numbered entry over ``nba_model_publish college-to-pro``; args forward verbatim (injects the ``college-to-pro`` subcommand).
Never calls stats.nba.com; publishes to ``nba_college_to_pro`` only with ``--publish``.
Usage::

    python -m nba_model_16_college_to_pro --inputs build_out/inputs --out build_out --dry-run
"""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    from nba_model_publish.cli import main as _main

    argv = list(argv) if argv is not None else sys.argv[1:]
    return _main(["college-to-pro", *argv])


if __name__ == "__main__":
    raise SystemExit(main())
