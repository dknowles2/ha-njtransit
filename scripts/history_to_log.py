#!/usr/bin/env python3
"""Write the integration's track history in the nypenn.live change-log format.

There are two reasons to have the same data in a second format.

First, the data is kept. `njtransit.track_history` keeps only a window: the
integration keeps about a month and removes the oldest day. So the August rows
that started issue #35 are no longer in Home Assistant. They are only in the
last diagnostics file that recorded them. A change log only gets new lines,
and nothing removes old lines.

Second, the nypenn.live tools already read this format, and a departure that
the official board showed is what their feed calls `track_source: confirmed`.
In this format, our history loads into `nypenn.py` next to theirs, and uses
the same replay, the same `truth` and the same step function. We do not need a
third loader with rules that are a little different.

**What this file does not contain.** The store records *that* the board showed
a track, and how long before departure. It does not record the board for each
minute, as the collector does. So each departure becomes one `change` at the
time when its track appeared, and one `poll` at the same time to say that the
board was read then. There are no heartbeat lines between them, because none
were recorded. So `truth` and the tables for each tier are correct for this
file, but the lead-time table is not: nothing was seen at T-30, and the reader
correctly says so. A record that never got a track is written at its departure
time with `track` null. At that time, we know that it was on the board.

The script adds no made-up data. A track change is kept as an extra
`first_track` field, not as a second event with a made-up time. All fields
from the store are copied, so no data is lost. Readers that do not know the
extra keys ignore them.

Usage:
    python scripts/history_to_log.py njtransit.track_history --out history.jsonl

It uses only the standard library. This is an analysis tool, and it is not
part of the integration.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/New_York")

# The store keys each day's rows as "Station|YYYY-MM-DD".
KEY_SEPARATOR = "|"


def departure_epoch(day: date, scheduled: str) -> int:
    """Return the scheduled departure as a Unix timestamp.

    `scheduled` is only "HH:MM". The day comes from the store key. It is the
    local time at the station. The board shows this time, and the collector's
    `departure_time` uses it too.
    """
    hour, _, minute = scheduled.partition(":")
    local = datetime.combine(day, time(int(hour), int(minute)), tzinfo=TZ)
    return int(local.timestamp())


def records(store: dict[str, Any]) -> list[dict[str, Any]]:
    """Return change-log lines for all rows in the store, oldest first."""
    out: list[dict[str, Any]] = []
    days = store.get("data", store).get("days", {})
    for key, rows in days.items():
        station, _, iso = key.partition(KEY_SEPARATOR)
        day = date.fromisoformat(iso)
        for row in rows:
            departs = departure_epoch(day, row["scheduled"])
            assigned = row.get("assigned_at")
            # The only time that the store knows is correct. A track that was
            # never shown has no such time. The departure minute is the last
            # time when the row was surely on the board.
            seen_at = departs - assigned if assigned is not None else departs
            change = {
                "type": "change",
                "t": seen_at,
                "station": station,
                "train_id": str(row["train_id"]),
                "departure_time": departs,
                "line": row.get("line"),
                "destination": None,
                "last_seen_on_track": None,
                "withheld": False,
                "track": row.get("track"),
                # Our data comes from the official board. Their feed uses this
                # value for that, so the two files agree on what is true, and
                # nothing must convert between them.
                "track_source": "confirmed" if row.get("track") else None,
                "top3": None,
            }
            # All the data from the store that has no field in the log format.
            # Readers that do not know these keys ignore them. A reader that
            # needs them still has them.
            for extra in (
                "assigned_at",
                "first_track",
                "seen_trackless",
                "delay_at_assignment",
                "final_status",
                "final_delay",
                "worst_delay",
            ):
                change[extra] = row.get(extra)
            out.append(change)
            out.append({"type": "poll", "t": seen_at, "rows": None, "changes": 1})
    out.sort(key=lambda r: (r["t"], r["type"] != "change"))
    return out


def main() -> int:
    """Convert a store file to a change log."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "store", type=Path, help="njtransit.track_history from .storage"
    )
    parser.add_argument("--out", type=Path, required=True, help="change log to write")
    parser.add_argument(
        "--station", help="only this station (default: every station in the store)"
    )
    args = parser.parse_args()

    store = json.loads(args.store.read_text(encoding="utf-8"))
    lines = records(store)
    if args.station:
        lines = [r for r in lines if r.get("station", args.station) == args.station]

    header = {
        "type": "note",
        "source": "homeassistant njtransit.track_history",
        "converted_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "store_version": store.get("version"),
        "changes": sum(1 for r in lines if r["type"] == "change"),
    }
    with args.out.open("w", encoding="utf-8") as handle:
        handle.write(json.dumps(header, separators=(",", ":")) + "\n")
        for record in lines:
            handle.write(json.dumps(record, separators=(",", ":")) + "\n")
    print(f"wrote {header['changes']} departures to {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
