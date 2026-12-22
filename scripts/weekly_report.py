#!/usr/bin/env python3
"""Score the signal platform each week, and keep the results.

Each run makes:

* a Markdown report with the date, and a copy named `latest.md`;
* new rows in `signal.csv`, one for each scored service day. So you can plot
  changes over time from one file, and nobody must read and compare many
  reports.

Before, this report had three more sections: a table of eight models that we
wrote by hand and one trained ranking model that predicted the track from the
board's history, the weights of that ranking model, and the score of
nypenn.live's published predictions. They ran each week from September to
November 2026. The target, set before we had any data, was 60% top-1. The best
model stayed between 23% and 28% for all of that time, while the data
increased three times. This showed that the board's history does not tell
which track a train will use, and more history does not help. We removed
these sections, and the request for Home Assistant diagnostics that they
needed. They are in the Git history. The last commit that has them is the
merge of #80.

Usage:
    python scripts/weekly_report.py --out ~/nypenn/reports \\
        --raildata-log ~/nypenn/raildata.jsonl

It uses only the standard library. This is an operations tool, and it is
not part of the integration.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import signal_accuracy

SIGNAL_COLUMNS = [
    "run",
    "day",
    "posted",
    "covered",
    "agreed",
    "healed",
    "corrections",
    "median_lead",
    "median_head_start",
]

# The maximum age of the newest record in the collector's log before the
# report shows a warning. Twelve hours, not a day: the collector polls every
# thirty seconds, so half a day with no data is more than a thousand failed
# polls. That does not occur with no cause.
#
# We added this because it occurred. In August, the computer had no outbound
# network for 57 hours. The collector correctly logged the failures and
# continued. The weekly report continued to print the same accuracy tables
# from old data, and an old section looks the same as a current one. The
# numbers were correct, but they were for last Tuesday, and they seemed to be
# for today.
STALE_AFTER = timedelta(hours=12)

# How much of the end of a log the report reads to find the newest record.
# Each record is one line of much less than a kilobyte, so this always
# includes some records, and the report does not read the 900MB before them.
_TAIL_BYTES = 64 * 1024


def last_record_at(path: Path) -> datetime | None:
    """Return the time when the newest record in a collector log was written.

    This reads the end of the file, and does not read all of the file. The
    first line that it reads can be cut, and the last line can be incomplete
    if the collector writes to it at that time. So it skips lines that it
    cannot parse.
    """
    with path.open("rb") as file:
        file.seek(0, 2)
        size = file.tell()
        file.seek(max(0, size - _TAIL_BYTES))
        tail = file.read().decode("utf-8", errors="replace")
    for line in reversed(tail.splitlines()):
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and isinstance(record.get("t"), (int, float)):
            return datetime.fromtimestamp(record["t"], UTC)
    return None


def signal_section(
    logs: list[Path], days: int | None, run_at: datetime
) -> tuple[str, list[dict[str, Any]]]:
    """Return the score of the signal platform, from the collector's logs.

    The time period is applied here, not in the body of the report. The change
    log increases by about 300MB a month, and the collector computer also runs
    this script. A run that loaded all of it to print two weeks would be
    stopped by the system on the computer that it reports on.

    `run_at` is a parameter, and the script does not read it from the clock.
    So the age check uses the time that the report describes.
    """
    present = [path for path in logs if path.is_file()]
    if not present:
        return "No collector logs found.\n", []

    lines = []
    newest = [at for at in (last_record_at(path) for path in present) if at]
    if not newest:
        lines += ["**The collector logs hold no readable records.**", ""]
    elif run_at - max(newest) > STALE_AFTER:
        behind = run_at - max(newest)
        lines += [
            (
                f"**Stale: collection stops "
                f"{behind.total_seconds() / 3600:.0f} hours before this run** "
                f"(last record {max(newest).strftime('%Y-%m-%d %H:%M %Z')}). "
                "Everything below describes that earlier period, not this one."
            ),
            "",
        ]

    since = (
        datetime.now(signal_accuracy.TZ).date() - timedelta(days=days)
        if days is not None
        else None
    )
    section, rows = signal_accuracy.report(signal_accuracy.load(*present, since=since))
    return "\n".join(lines) + section, rows


def append_csv(path: Path, columns: list[str], rows: list[dict[str, Any]]) -> None:
    """Add rows. Write the header only when the file is new.

    Add rows, and do not write the file again. These files record what was
    true in each week. A run that calculated old weeks again would remove the
    changes over time that the files exist to show.
    """
    if not rows:
        return
    new = not path.exists()
    with path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        if new:
            writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    """Score the collector's log and write the report."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="report directory")
    parser.add_argument(
        "--raildata-log",
        type=Path,
        nargs="+",
        required=True,
        help="collector change logs to score the signalled platform from",
    )
    parser.add_argument(
        "--signal-days",
        type=int,
        default=14,
        help="how many days of collector log to score (default: 14)",
    )
    args = parser.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    started = datetime.now(UTC)
    run = started.strftime("%Y-%m-%d")

    section, signal_rows = signal_section(args.raildata_log, args.signal_days, started)
    parts = [
        f"# Signalled platform — {run}",
        "",
        "## New York Penn: signalled platform vs the board",
        "",
        section,
        "",
    ]
    append_csv(
        args.out / "signal.csv",
        SIGNAL_COLUMNS,
        [{"run": run, **row} for row in signal_rows],
    )

    report = args.out / f"{run}.md"
    report.write_text("\n".join(parts), encoding="utf-8")
    (args.out / "latest.md").write_text("\n".join(parts), encoding="utf-8")
    print(f"wrote {report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
