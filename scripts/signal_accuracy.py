#!/usr/bin/env python3
"""Compare the signal platform with the departure board that came after it.

`collect_raildata.py` records two things, one minute apart: the track where
the signal system shows a train, and what the public board shows. This
integration says that the first is correct, and comes twenty minutes before
the second. That is a statement about those two columns. Before this script,
somebody measured it by hand each time someone asked. This module does that
measurement in one fixed way, so it gives the same number each week.

**The score uses the board's last track, not its first.** This is the only
decision in this script that we had to make, and it changed the result.
Sometimes the board shows a track and corrects it in the same minute. This
occurred ten times in the first six weeks of data. Two of those times, the
signal already showed the corrected track. When we scored against the first
track, those were misses: the signal was correct before the board stopped
being wrong, and it lost points. A passenger walks to the last track shown, so
that is the correct answer. `corrections` reports how often the two were
different, so that you can see this decision.

Only a small set of data counts as a signal, on purpose: the last platform
seen at or before the time when the board first shows a track. The
integration would show exactly that at that time (`RailDataClient` keeps the
latest platform for each train and run, SPEC §2.9). So the score describes
what the integration does, not a better rule that we made later. Platforms
seen later are not scored, but they are still used: `healed` counts the misses
where the feed showed the correct platform before departure, which the client
would have used. For a person at Penn, the important number is how long a
wrong answer was on their phone, not if one was ever calculated.

Coverage is the other half, and it is lower: a signal is possible only for a
train whose cars are seen on a platform circuit, which is about two
departures in three. If the feed never showed a platform, the report shows
no answer, never a guess.

Usage:
    python scripts/signal_accuracy.py --log ~/nypenn/raildata.jsonl
    python scripts/signal_accuracy.py --log ~/nypenn/raildata.jsonl --days 7

It uses only the standard library and the integration's `api/circuits.py`,
which also uses only the standard library. This is an analysis tool, and it
is not part of the integration.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import statistics
from collections import defaultdict
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/New_York")

# The station whose departures the collector records.
STATION = "NY"

# The integration's decoder, loaded from its path, not imported.
#
# Before, this module had a copy of the decode formula, and the copy became
# different. In 2026.9.1, the integration's decoder was changed because one
# Penn circuit in eight has no `A`/`B` suffix. The copy was not changed. So for
# a month, the research numbers measured a decoder that nobody used. Because
# we read the integration's file, the score describes what is on people's
# phones.
#
# We load it from its path because an import of
# `custom_components.njtransit.api.circuits` runs the `__init__` of the
# integration's package, which needs Home Assistant. The collector computer
# runs this with a plain Python. `circuits.py` uses only the standard library.
# `test_signal_accuracy` checks that this load works when Home Assistant cannot
# be imported. So if someone adds an import there, that test fails first.
_CIRCUITS = (
    Path(__file__).resolve().parent.parent
    / "custom_components"
    / "njtransit"
    / "api"
    / "circuits.py"
)


def _load_decoder() -> Callable[[str, str | None], str | None]:
    """Return the integration's `decode_platform`. Do not import the integration."""
    spec = importlib.util.spec_from_file_location("_njt_circuits", _CIRCUITS)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load the circuit decoder from {_CIRCUITS}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    decoder: Callable[[str, str | None], str | None] = module.decode_platform
    return decoder


_decode_platform = _load_decoder()


def decode(circuit: str | None) -> str | None:
    """Return the Penn platform of a track circuit, or None."""
    return _decode_platform(STATION, circuit)


# The feed's format for a scheduled departure, for example
# `14-Sep-2026 09:27:00 PM`.
SCHED_FORMAT = "%d-%b-%Y %I:%M:%S %p"

# `sched_dep` is the vehicle feed's `SCHED_DEP_TIME`. It does *not* stay the
# same for a run. It is the scheduled time of the next stop of the train, so
# it changes until the end of the line. In one recent period, 6,233 of 6,458
# train-days had more than one value.
#
# So the key of a run is the train number and a gap in the records, not that
# field. A key on that field seemed to work, because only a part that has a
# board track becomes a scored run, and that is usually one of them. But it
# put the later platform data of a run into separate parts with no error, so
# `healed` was too low. The script still reads the value one time, from the
# record that has the board's first track. At that time the train is at the
# terminal, so its next stop is this departure.
RUN_GAP = timedelta(hours=3)

# Only departures are scored. The collector records both directions (the last
# circuit of an eastbound train shows an arrival). But the board that we
# compare with is a departure board, and it shows no track for an arrival.
DEPARTING = "Westbound"


class Run(NamedTuple):
    """One departure, the signal before it, and what the board showed."""

    day: date
    train_id: str
    scheduled: datetime
    line: str | None

    board_first: str
    """The first track that the board showed. Never empty: a run with no track
    is not a `Run`, because there is nothing to compare with."""

    board_first_at: datetime
    board_final: str
    """The last track that the board showed. Passengers went to this track."""

    signal: str | None
    """The platform where the signal system showed this train when the board
    showed a track, or None if it never showed the train on a platform."""

    signal_first_at: datetime | None
    """When the platform was *first* seen. The lead time starts here. The cars
    of a train are often seen, removed from the feed, and seen again. The lead
    starts at the first time, because the answer existed from then."""

    healed: bool
    """A wrong signal that the feed corrected before departure.

    False for all runs whose signal was correct, so this is only read with a
    miss.
    """

    @property
    def covered(self) -> bool:
        """True if the signal showed a platform before the board showed a track."""
        return self.signal is not None

    @property
    def agreed(self) -> bool:
        """True if the signal showed the track that the train left from."""
        return self.signal is not None and self.signal == self.board_final

    @property
    def corrected(self) -> bool:
        """True if the board changed the track after it first showed one."""
        return self.board_first != self.board_final

    @property
    def lead_minutes(self) -> float | None:
        """Minutes from when the platform was first seen to the timetable time."""
        if self.signal_first_at is None:
            return None
        return (self.scheduled - self.signal_first_at).total_seconds() / 60

    @property
    def head_start_minutes(self) -> float | None:
        """Minutes that the signal came before the board's first track."""
        if self.signal_first_at is None:
            return None
        return (self.board_first_at - self.signal_first_at).total_seconds() / 60


class Summary(NamedTuple):
    """How the signal did over a set of runs."""

    posted: int
    """Departures for which the board showed a track, scored or not."""

    covered: int
    agreed: int
    healed: int
    corrections: int
    """Runs where the board's first track was not its last track."""

    lead: list[float]
    head_start: list[float]
    misses: list[Run]

    @property
    def accuracy(self) -> float | None:
        """Percentage of answered departures where the signal was correct."""
        return self.agreed / self.covered if self.covered else None

    @property
    def coverage(self) -> float | None:
        """Percentage of departures with a board track that had a signal."""
        return self.covered / self.posted if self.posted else None


def _parse_scheduled(text: str | None) -> datetime | None:
    """Return the scheduled departure with a time zone, or None if not valid."""
    if not text:
        return None
    try:
        return datetime.strptime(text, SCHED_FORMAT).replace(tzinfo=TZ)
    except ValueError:
        return None


def load(*paths: Path, since: date | None = None) -> list[Run]:
    """Replay collector logs into one `Run` per scored departure.

    This reads one line at a time and filters by `since` before it keeps
    anything. The change log is more than 300MB after a month, and you never
    need all of it. If the script keeps only the period that you ask for, the
    report runs on the collector computer. If not, the system stops it there.

    Runs for which the board never showed a track are removed. They are most
    of the collector's data (each poll of a departure an hour later), and
    there is nothing in them to score.
    """
    by_train: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for path in paths:
        with path.open(encoding="utf-8") as file:
            for line in file:
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    # A last line that is not complete. This occurs when the
                    # script reads the log while the collector writes to it.
                    # If we skip it, we lose one record. If we reject the
                    # whole file, we lose the report.
                    continue
                if record.get("type") != "change":
                    continue
                when = record.get("t")
                if when is None:
                    continue
                if (
                    since is not None
                    and datetime.fromtimestamp(when, TZ).date() < since
                ):
                    continue
                by_train[str(record["train_id"])].append(record)

    runs = []
    for train_id, records in by_train.items():
        records.sort(key=lambda r: r["t"])
        for group in _split_runs(records):
            run = _score_run(train_id, group)
            if run is not None:
                runs.append(run)
    return sorted(runs, key=lambda r: (r.scheduled, r.train_id))


def _split_runs(records: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Split one train's records, in time order, into separate journeys.

    A train number runs one time each service day, so a gap of hours is the
    next day's train, not a stop in this one. The split uses the gap and not
    the date, because a departure at 23:50 is recorded before and after
    midnight, and a date key would cut that run into two parts.
    `analyze_tracks.join_outcomes` searches the days next to each day for the
    same reason.
    """
    groups: list[list[dict[str, Any]]] = []
    for record in records:
        at = datetime.fromtimestamp(record["t"], TZ)
        if groups and at - datetime.fromtimestamp(groups[-1][-1]["t"], TZ) <= RUN_GAP:
            groups[-1].append(record)
        else:
            groups.append([record])
    return groups


def _score_run(train_id: str, records: list[dict[str, Any]]) -> Run | None:
    """Make one `Run`, or None when this departure cannot be scored."""
    postings = [
        r for r in records if r.get("board_track") and r.get("direction") == DEPARTING
    ]
    if not postings:
        return None

    first, last = postings[0], postings[-1]
    # Read from the record that has the first track. At that time the train is
    # still at the terminal, and its next stop is this departure. See RUN_GAP
    # for why the script does not read it from each record.
    scheduled = _parse_scheduled(first.get("sched_dep"))
    if scheduled is None:
        return None

    board_first = str(first["board_track"]).strip()
    board_final = str(last["board_track"]).strip()
    posted_at = datetime.fromtimestamp(first["t"], TZ)
    left_board_at = datetime.fromtimestamp(last["t"], TZ)

    # Platform data, split at the time when the board showed a track. The data
    # at or before that time is what the integration could show. The data
    # after it is used only to see if a miss was corrected ("healed").
    #
    # The last board track, not the timetable, is the end of the period for
    # healing. A wrong track is on the phone for as long as the row is on the
    # board, and the row of a late train stays after its scheduled time.
    before: list[tuple[datetime, str]] = []
    after: list[str] = []
    for record in records:
        platform = decode(record.get("circuit"))
        if platform is None:
            continue
        at = datetime.fromtimestamp(record["t"], TZ)
        if at <= posted_at:
            before.append((at, platform))
        elif at <= left_board_at:
            after.append(platform)

    signal = before[-1][1] if before else None
    signal_first_at = before[0][0] if before else None
    healed = signal is not None and signal != board_final and board_final in after

    return Run(
        day=scheduled.date(),
        train_id=train_id,
        scheduled=scheduled,
        line=first.get("line"),
        board_first=board_first,
        board_first_at=posted_at,
        board_final=board_final,
        signal=signal,
        signal_first_at=signal_first_at,
        healed=healed,
    )


def summarize(runs: list[Run]) -> Summary:
    """Calculate the numbers that a report prints from the runs."""
    covered = [run for run in runs if run.covered]
    return Summary(
        posted=len(runs),
        covered=len(covered),
        agreed=sum(1 for run in covered if run.agreed),
        healed=sum(1 for run in covered if run.healed),
        corrections=sum(1 for run in runs if run.corrected),
        lead=[run.lead_minutes for run in covered if run.lead_minutes is not None],
        head_start=[
            run.head_start_minutes
            for run in covered
            if run.head_start_minutes is not None
        ],
        misses=[run for run in covered if not run.agreed],
    )


def by_day(runs: list[Run]) -> dict[date, Summary]:
    """Make a summary for each service day, oldest first."""
    grouped: dict[date, list[Run]] = defaultdict(list)
    for run in runs:
        grouped[run.day].append(run)
    return {day: summarize(grouped[day]) for day in sorted(grouped)}


def _median(values: list[float]) -> str:
    """Return a median with one decimal, or a dash when there is no data."""
    return f"{statistics.median(values):.1f}" if values else "-"


def _pct(part: int, whole: int) -> str:
    """Return a percentage, or a dash when the divisor is zero."""
    return f"{part / whole:.0%}" if whole else "-"


def report(runs: list[Run]) -> tuple[str, list[dict[str, Any]]]:
    """Return the Markdown section, and the same numbers as CSV rows."""
    if not runs:
        return "No scored departures in this window.\n", []

    total = summarize(runs)
    lines = [
        "| day | posted | signalled first | right | median lead | head start |",
        "|---|---|---|---|---|---|",
    ]
    rows = []
    for day, summary in by_day(runs).items():
        lines.append(
            f"| {day} | {summary.posted} "
            f"| {summary.covered} ({_pct(summary.covered, summary.posted)}) "
            f"| {summary.agreed}/{summary.covered} "
            f"({_pct(summary.agreed, summary.covered)}) "
            f"| {_median(summary.lead)} min | {_median(summary.head_start)} min |"
        )
        rows.append(
            {
                "day": day.isoformat(),
                "posted": summary.posted,
                "covered": summary.covered,
                "agreed": summary.agreed,
                "healed": summary.healed,
                "corrections": summary.corrections,
                "median_lead": _median(summary.lead),
                "median_head_start": _median(summary.head_start),
            }
        )
    lines.append(
        f"| **all** | {total.posted} "
        f"| {total.covered} ({_pct(total.covered, total.posted)}) "
        f"| {total.agreed}/{total.covered} "
        f"({_pct(total.agreed, total.covered)}) "
        f"| {_median(total.lead)} min | {_median(total.head_start)} min |"
    )

    lines += [
        "",
        (
            f"Scored against the board's last posting. It revised its own "
            f"answer on {total.corrections} of {total.posted} departures; "
            "scoring against the first posting would count those revisions "
            "against the signal."
        ),
    ]
    if total.misses:
        healed = sum(1 for run in total.misses if run.healed)
        lines += [
            "",
            (
                f"{len(total.misses)} wrong. The feed went on to show the "
                f"right platform before departure on {healed} of them, which "
                "the client picks up; the rest were never visible."
            ),
            "",
            "| day | train | scheduled | signalled | left from | line |",
            "|---|---|---|---|---|---|",
        ]
        for run in total.misses:
            lines.append(
                f"| {run.day} | {run.train_id} "
                f"| {run.scheduled.strftime('%H:%M')} | {run.signal} "
                f"| {run.board_final} | {run.line or '-'} |"
            )
    return "\n".join(lines) + "\n", rows


def main() -> int:
    """Score the collector's logs and print the report."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--log",
        type=Path,
        nargs="+",
        required=True,
        help="collector change logs to score",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=None,
        help="only score the last N service days (default: all of them)",
    )
    args = parser.parse_args()

    since = None
    if args.days is not None:
        # The day at Penn, not on the computer. The collector can run in any
        # time zone, and a service day uses local time.
        since = datetime.now(TZ).date() - timedelta(days=args.days)
    runs = load(*args.log, since=since)
    section, _ = report(runs)
    print(section)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
