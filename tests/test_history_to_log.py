"""Write the integration's store in the change-log format.

The store keeps only a window, and this file is the copy that stays. So the
important rule is that nothing is lost and nothing is added: each row becomes a
record, each track stays, and data that the store did not have stays missing.
The script does not fill it with a time that seems correct.
"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from history_to_log import departure_epoch, records

TZ = ZoneInfo("America/New_York")


def store(*rows: dict) -> dict:
    """Return a store with one day at Penn with these rows."""
    return {
        "version": 1,
        "data": {"days": {"New York Penn Station|2026-08-20": list(rows)}},
    }


def test_the_departure_lands_on_the_right_instant() -> None:
    """Read "HH:MM" and the day key as the local time at the station.

    Local time, not UTC, because the board shows local time and the
    collector's `departure_time` uses it. So both files use the same keys.
    """
    from datetime import date

    epoch = departure_epoch(date(2026, 8, 20), "18:30")

    assert datetime.fromtimestamp(epoch, TZ) == datetime(2026, 8, 20, 18, 30, tzinfo=TZ)


def test_a_posted_track_becomes_a_confirmed_change_at_posting_time() -> None:
    """The only time that the store knows is when the track appeared."""
    row = {
        "train_id": 6613,
        "scheduled": "18:30",
        "line": "M&E",
        "track": "4",
        "assigned_at": 600,
        "first_track": None,
    }

    [change, poll] = records(store(row))

    assert change["track"] == "4"
    assert change["track_source"] == "confirmed"
    assert change["departure_time"] - change["t"] == 600
    assert poll["t"] == change["t"], "the board was looked at when the track was seen"


def test_a_train_that_never_got_a_track_is_not_given_one() -> None:
    """No track, no `confirmed`, and the record has the departure time (the
    last time when the row was surely on the board), not a guess."""
    row = {
        "train_id": 6613,
        "scheduled": "18:30",
        "line": "M&E",
        "track": None,
        "assigned_at": None,
    }

    [change, _] = records(store(row))

    assert change["track"] is None
    assert change["track_source"] is None
    assert change["t"] == change["departure_time"]


def test_a_reassignment_rides_along_rather_than_becoming_an_event() -> None:
    """The store knows the first track but not when it changed.

    A second event would need a time that the store never had. The extra
    field keeps the fact, and no time is made up.
    """
    row = {
        "train_id": 6613,
        "scheduled": "18:30",
        "line": "M&E",
        "track": "4",
        "assigned_at": 600,
        "first_track": "7",
        "worst_delay": 12,
    }

    [change, _] = records(store(row))

    assert change["first_track"] == "7"
    assert change["worst_delay"] == 12


def test_nothing_is_dropped() -> None:
    """One change and one poll for each row, for any number of rows."""
    rows = [
        {
            "train_id": n,
            "scheduled": f"{8 + n // 60:02d}:{n % 60:02d}",
            "line": "NEC",
            "track": "3",
            "assigned_at": 500,
        }
        for n in range(40)
    ]

    out = records(store(*rows))

    assert sum(1 for r in out if r["type"] == "change") == 40
    assert sum(1 for r in out if r["type"] == "poll") == 40
    assert out == sorted(out, key=lambda r: (r["t"], r["type"] != "change"))
