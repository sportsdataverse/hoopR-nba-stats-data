"""Stage 17: how each NBA team and coach uses timeouts, by season (from the published releases).

Thin numbered entry over ``nba_model_publish timeout-habits``; args forward verbatim (injects the ``timeout-habits`` subcommand).
Never calls stats.nba.com; publishes to ``nba_timeout_habits`` only with ``--publish``.
Usage::

    python -m nba_model_17_timeout_habits --inputs build_out/inputs --out build_out --dry-run
"""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    from nba_model_publish.cli import main as _main

    argv = list(argv) if argv is not None else sys.argv[1:]
    return _main(["timeout-habits", *argv])


if __name__ == "__main__":
    raise SystemExit(main())
