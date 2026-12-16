"""Stage 30 -- team_strength.

Thin shim over the tested build package: the pipeline logic lives in
``nba_data_build.reshape``; this file exists so the stage sequence is readable
from a directory listing.

Adjusted ratings, strength of schedule and victory, pace and the four factors per team
and season (sdv-py ``sportsdataverse.nba.nba_team_strength``), from the committed
``{--base}/possessions`` and ``{--base}/schedules`` v3 parquets. Regular season only.
Needs no raw store. Seasons run from 1997 (END-year seasons: 1997 = 1996-97).

Equivalent to::

    python -m nba_data_build.reshape --datasets team_strength --seasons <year>
"""

from __future__ import annotations

import sys

from nba_data_build.reshape.cli import main

DATASET = "team_strength"

if __name__ == "__main__":
    # DATASET is appended, not prepended: argparse keeps the LAST occurrence of
    # an option, so a stray --datasets cannot make stage 30 build something else.
    sys.exit(main([*sys.argv[1:], "--datasets", DATASET]))
