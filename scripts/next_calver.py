#!/usr/bin/env python3
"""Calculate the version of the next release.

Tags are CalVer, `year.month.patch`, with no `v` (AGENTS.md, "Releases"). The
first release of a month is `.0`. Each release after it in the same month is
the next patch. This script does only that. It exists because release-drafter
cannot do it: the action can only increase one semver number of the last tag.
So alone, it gave `2026.9.4` in November: a September version, two months
late. The release-drafter workflow gives this script's result to the action's
`version` input, which replaces the version that the action calculated.

The month is the month in New York. The trains are there, and so is the
person who makes the release. A UTC month would change at 7 or 8 p.m. local
time on the last day.

Usage:
    python scripts/next_calver.py --latest 2026.9.3          # -> 2026.11.0 in November
    python scripts/next_calver.py --latest ""                # no release yet -> .0

It uses only the standard library. This is a release tool, and it is not
part of the integration.
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date, datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/New_York")

# A `v` at the start is permitted, because the release workflow permits one
# when it writes the manifest. This repository never used other formats. If
# the script guessed, it could make a draft release with a wrong number.
_CALVER = re.compile(r"v?(\d{4})\.(\d{1,2})\.(\d+)")


def next_version(latest: str | None, today: date) -> str:
    """Return the version for the next release.

    :param latest: The newest published release's tag, or None when there
        has never been one.
    :param today: The date the release would be cut, in New York.
    :raise ValueError: ``latest`` is not a CalVer tag.
    """
    if not latest:
        return f"{today.year}.{today.month}.0"

    found = _CALVER.fullmatch(latest.strip())
    if found is None:
        raise ValueError(f"latest release tag {latest!r} is not year.month.patch")
    year, month, patch = (int(part) for part in found.groups())

    if (year, month) == (today.year, today.month):
        return f"{year}.{month}.{patch + 1}"
    if (year, month) > (today.year, today.month):
        # A release with a date after today: a clock or time zone difference,
        # or a mistake in a tag made by hand. If we went back to this month's
        # `.0`, a newer build would have a lower version, and HACS would think
        # it is a downgrade. So keep the newer month and increase the patch.
        return f"{year}.{month}.{patch + 1}"
    return f"{today.year}.{today.month}.0"


def main() -> int:
    """Print the next version after the latest release that is given."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--latest",
        required=True,
        help="the newest published release's tag; empty when there is none",
    )
    args = parser.parse_args()
    try:
        print(next_version(args.latest or None, datetime.now(TZ).date()))
    except ValueError as error:
        print(f"::error::{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
