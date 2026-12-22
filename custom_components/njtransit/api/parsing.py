"""Change the NJ Transit responses into the models in :mod:`.models`.

Two rules apply to all of the code here.

**No code raises an error for an unknown value.** The values that this
endpoint uses are not documented, and we assume that the lists are not
complete. So unknown statuses, colors and line codes become a special
"unknown" value, and the code keeps the original value. If a parser raised an
error, one unusual board row would stop the whole coordinator update.

**Times are clock times as text**, for example ``"8:25 AM"``, with no date,
no time zone and no offset. The code reads all times as ``America/New_York``,
and it handles times after midnight explicitly.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any, Final
from zoneinfo import ZoneInfo

from .models import (
    Car,
    CrowdLevel,
    Departure,
    DepartureBoard,
    NearbyStation,
    RailLine,
    ScheduledTrip,
    Station,
    Stop,
    SystemAlert,
    TrainStatus,
)
from .queries import RAIL_ROUTE_TYPE, WALK_ROUTE_TYPE

TZ = ZoneInfo("America/New_York")

_CLOCK_FORMAT = "%I:%M %p"

# If a parsed time is more than this much before now, the code reads it as a
# time tomorrow. On a board from 23:50, "12:05 AM" is the next day, but
# "11:40 PM" for a train that just left is not. Three hours separates the two,
# and it is not so long that a really old row moves to tomorrow.
_ROLLOVER_GRACE = timedelta(hours=3)

# Matches "train 6612" and "train #6607". It uses `\w` and not `\d`, because
# train IDs are not always numbers: Trenton's board has Amtrak "A79".
_TRAIN_RE = re.compile(r"\btrain\s+#?(\w{1,5})\b", re.IGNORECASE)

# Alerts often give a different train to take: "Please take train #7877, the
# 9:14 PM departure...". That train is the solution, not a problem, and the
# code must not report it as disrupted.
_SUBSTITUTE_MARKER = "please take"

_COUNTDOWN_RE = re.compile(r"\bin\s+(\d+)\s*min", re.IGNORECASE)

_STATUS_KEYWORDS: tuple[tuple[str, TrainStatus], ...] = (
    ("cancel", TrainStatus.CANCELLED),
    ("all aboard", TrainStatus.ALL_ABOARD),
    ("board", TrainStatus.BOARDING),
    ("depart", TrainStatus.DEPARTED),
    ("late", TrainStatus.DELAYED),
    ("delay", TrainStatus.DELAYED),
    ("on time", TrainStatus.ON_TIME),
    # The stop list writes it with no space, "OnTime", where the board writes
    # "on time". It is the same field name with the same meaning, but a
    # different spelling. This is one more place where the endpoint is not
    # consistent.
    ("ontime", TrainStatus.ON_TIME),
)

_CROWD_COLORS = {
    "#0b6623": CrowdLevel.LIGHT,
    "#ffd300": CrowdLevel.MODERATE,
    "#d22b2b": CrowdLevel.HEAVY,
}

# The alert feed uses some codes that cover more than one timetable line.
_LINE_UMBRELLAS = {
    "MNE": frozenset({"MNE", "MNEG"}),
    "BNTN": frozenset({"BNTN", "BNTNM"}),
    "MNBN": frozenset({"MNBN", "MNBNP"}),
    "NJCL": frozenset({"NJCL", "NJCLL"}),
}


def now_local() -> datetime:
    """Return the time now in the time zone of the railroad."""
    return datetime.now(UTC).astimezone(TZ)


def resolve_time(value: str | None, reference: datetime) -> datetime | None:
    """Change a clock time in text into a full datetime, from a reference time.

    :param value: A time such as ``"8:25 AM"``. Sometimes the API adds an
        extra space. The function accepts this.
    :param reference: The time when the code got the response. The function
        uses it to select the date, and to decide if the time is after
        midnight.
    :return: A datetime with a time zone, or ``None`` if the value is empty
        or cannot be read.
    """
    if not value or not value.strip():
        return None

    try:
        # DTZ007: no time zone, on purpose. The response has no time zone, so
        # there is no zone to parse. The code takes only the hour and minute,
        # and the zone comes from the reference below.
        clock = datetime.strptime(" ".join(value.split()), _CLOCK_FORMAT)
    except ValueError:
        return None

    reference = reference.astimezone(TZ)
    resolved = reference.replace(
        hour=clock.hour,
        minute=clock.minute,
        second=0,
        microsecond=0,
        fold=0,
    )

    # A time much earlier than the reference is on the next day. When the clock
    # goes back in the autumn, some times occur twice. `fold=0` uses the first
    # of the two, which is earlier and so is the safer value.
    if resolved.astimezone(UTC) < reference.astimezone(UTC) - _ROLLOVER_GRACE:
        resolved += timedelta(days=1)
    return resolved


def parse_countdown(status: str | None) -> int | None:
    """Return the minutes in a board status like ``"in 21 Min"``.

    :return: ``None`` when the status is empty or has no countdown. This is
        normal for departures more than about an hour away.
    """
    if not status:
        return None
    match = _COUNTDOWN_RE.search(status)
    return int(match.group(1)) if match else None


def parse_status(status: str | None) -> TrainStatus:
    """Change a status string from the board or the stop list to a standard
    value.

    The match ignores case and looks for substrings, because the API is not
    consistent: ``Cancelled`` and ``CANCELLED`` both occur in one response. A
    countdown such as ``"in 4 Min"`` means that the train runs normally.
    """
    if not status or not status.strip():
        return TrainStatus.UNKNOWN

    folded = status.casefold()
    for keyword, parsed in _STATUS_KEYWORDS:
        if keyword in folded:
            return parsed
    if _COUNTDOWN_RE.search(folded):
        return TrainStatus.ON_TIME
    return TrainStatus.UNKNOWN


def compute_delay(
    status: str | None,
    scheduled: datetime | None,
    reference: datetime,
) -> int | None:
    """Return how many minutes late a departure is.

    The board counts down to the *real* departure, and ``departureDate`` is the
    *scheduled* time. So the delay is the difference between them.

    :return: Minutes late, never less than zero. ``None`` when there is no
        live data to compare with. This is not the same as zero.
    """
    countdown = parse_countdown(status)
    if countdown is None or scheduled is None:
        return None

    actual = reference.astimezone(UTC) + timedelta(minutes=countdown)
    delay = (actual - scheduled.astimezone(UTC)).total_seconds() / 60
    return max(0, round(delay))


def extract_train_ids(message: str | None) -> frozenset[str]:
    """Get the train IDs from the text of an alert.

    Alert texts do not name trains in the same way: ``train 6612`` and
    ``train #6607`` both occur. They also often give a replacement train. The
    function removes that train, so that it is not reported as disrupted.

    The IDs are changed to upper case. The pattern ignores case, but
    ``findall`` returns the case that the text used. All code that uses these
    IDs compares them with a board train ID. So before this fix, an alert
    that said ``train a624`` about the board's ``A624`` matched nothing and
    disappeared: from the disruption reasons, from the alerts of each
    departure, and from the ``alerted`` event, with no error. This can occur
    only on lines with letters in their IDs, which is Amtrak at Trenton and
    Newark. It is exactly the type of problem that nobody sees.
    """
    if not message:
        return frozenset()

    head = re.split(_SUBSTITUTE_MARKER, message, flags=re.IGNORECASE)[0]
    return frozenset(found.upper() for found in _TRAIN_RE.findall(head))


def expand_line(abbreviation: str) -> frozenset[str]:
    """Change the line code of an alert into the timetable line codes that it
    covers.

    The alert feed uses ``MNE`` for the Morristown Line and the Gladstone
    Branch together. Unknown codes map to themselves.
    """
    return _LINE_UMBRELLAS.get(abbreviation, frozenset({abbreviation}))


def parse_crowd_level(color: str | None) -> CrowdLevel:
    """Decode the color code of each car on the board.

    We have seen only green and yellow in real data. We think that there is a
    red value, but we have not confirmed it. All other values become unknown,
    and the function does not raise an error.
    """
    if not color:
        return CrowdLevel.UNKNOWN
    return _CROWD_COLORS.get(color.strip().casefold(), CrowdLevel.UNKNOWN)


def parse_cars(capacity: dict[str, Any] | None) -> tuple[Car, ...]:
    """Make the list of cars from the ``capacity`` block of a board row.

    A missing capacity block is normal, because the board gives it only for
    trains that leave soon. It gives an empty tuple.
    """
    if not capacity:
        return ()

    cars: list[Car] = []
    for section in capacity.get("sections") or ():
        position = section.get("position") or ""
        for car in section.get("cars") or ():
            color = car.get("color") or ""
            cars.append(
                Car(
                    number=car.get("number") or "",
                    color=color,
                    level=parse_crowd_level(color),
                    position=position,
                )
            )
    return tuple(cars)


def parse_departure(item: dict[str, Any], reference: datetime) -> Departure | None:
    """Make a :class:`.Departure` from one board row.

    :return: ``None`` when the row has no train ID, or has a departure time
        that cannot be read. Such a row is not useful to show.
    """
    train_id = (item.get("trainID") or "").strip()
    scheduled = resolve_time(item.get("departureDate"), reference)
    if not train_id or scheduled is None:
        return None

    status_raw = item.get("status") or ""
    track = (item.get("track") or "").strip()
    inline = (item.get("inlineMessage") or "").strip()

    return Departure(
        train_id=train_id,
        scheduled=scheduled,
        destination=(item.get("destination") or "").strip(),
        line=(item.get("line") or "").strip(),
        line_abbreviation=(item.get("lineAbbreviation") or "").strip(),
        status=parse_status(status_raw),
        status_raw=status_raw,
        track=track or None,
        delay_minutes=compute_delay(status_raw, scheduled, reference),
        inline_message=inline or None,
        cars=parse_cars(item.get("capacity")),
    )


def parse_board(
    station: str,
    payload: dict[str, Any] | None,
    reference: datetime,
) -> DepartureBoard:
    """Make a :class:`.DepartureBoard` from a departure screens response."""
    payload = payload or {}
    departures = [
        departure
        for item in payload.get("items") or ()
        if (departure := parse_departure(item, reference)) is not None
    ]
    banner = (payload.get("bannerMsg") or "").strip()
    fullscreen = (payload.get("fullScreenMsg") or "").strip()

    return DepartureBoard(
        station=station,
        departures=tuple(departures),
        banner_message=banner or None,
        fullscreen_message=fullscreen or None,
    )


def parse_alert(item: dict[str, Any]) -> SystemAlert:
    """Make a :class:`.SystemAlert` from one system status entry."""
    message = item.get("message") or ""
    html = (item.get("msg_richtext") or "").strip()
    url = (item.get("msg_url") or "").strip()

    return SystemAlert(
        line_abbreviation=(item.get("abbreviation") or "").strip(),
        message=message,
        service=(item.get("service") or "").strip(),
        is_advisory=item.get("advisoryAlert") == "1",
        train_ids=extract_train_ids(message),
        message_html=html or None,
        url=url or None,
    )


def parse_alerts(payload: list[dict[str, Any]] | None) -> tuple[SystemAlert, ...]:
    """Make alerts from a system status response."""
    return tuple(parse_alert(item) for item in payload or ())


def parse_stations(payload: list[dict[str, Any]] | None) -> tuple[Station, ...]:
    """Make the official station list.

    The function keeps the extra rows for the same station. The caller
    decides if it removes duplicates by :attr:`~.Station.penta_id`. The
    config flow needs one entry for each station, but name lookup needs all
    of the names.
    """
    stations = []
    for item in payload or ():
        title = (item.get("title") or "").strip()
        penta_id = (item.get("pentaStationID") or "").strip()
        if not title or not penta_id:
            continue
        stations.append(
            Station(
                title=title,
                penta_id=penta_id,
                accessible=item.get("accessible"),
            )
        )
    return tuple(stations)


# The API gives distances in feet. No documentation says so. We found it by
# comparing a known distance with the coordinates that the trip planner gives.
_FEET_TO_METRES: Final = 0.3048


def parse_nearby_stations(
    payload: list[dict[str, Any]] | None,
) -> tuple[NearbyStation, ...]:
    """Return the stations near a location, nearest first."""
    found: list[NearbyStation] = []
    for item in payload or []:
        title = (item.get("title") or "").strip()
        penta_id = (item.get("pentaStationID") or "").strip()
        if not title or not penta_id:
            continue
        try:
            metres = float(item["distance"]) * _FEET_TO_METRES
        except KeyError, TypeError, ValueError:
            # The code cannot sort a row that has no usable distance, and the
            # sort is the only reason for the request. It is better to remove
            # the row than to put it first with a value of zero.
            continue
        found.append(NearbyStation(title=title, penta_id=penta_id, metres=metres))
    return tuple(sorted(found, key=lambda station: station.metres))


def parse_station_coordinates(
    payload: list[dict[str, Any]] | None, title: str
) -> tuple[float, float] | None:
    """Return the coordinates of exactly ``title``, or ``None``.

    Only an exact title match counts. For a title that it does not know, this
    operation still gives an answer: real stations several miles away. So if
    the code used the first row, it would give a wrong location with no
    warning, and not "no location". See SPEC §3.9.
    """
    for item in payload or []:
        if (item.get("title") or "").strip() != title:
            continue
        try:
            return float(item["latitude"]), float(item["longitude"])
        except KeyError, TypeError, ValueError:
            return None
    return None


def parse_lines(payload: list[dict[str, Any]] | None) -> tuple[RailLine, ...]:
    """Make the list of rail lines."""
    return tuple(
        RailLine(
            id=(item.get("id") or "").strip(),
            title=(item.get("title") or "").strip(),
            abbreviation=(item.get("abbreviation") or "").strip(),
        )
        for item in payload or ()
        if (item.get("abbreviation") or "").strip()
    )


def _terminal_time(trip: dict[str, Any]) -> str | None:
    """Return when the trip really ends.

    This is not the arrival of the last *rail* leg, on purpose. A trip with
    more than one mode continues after its last train. If the code used the
    rail leg, it would show the arrival at the destination as the time when
    you get to the place where you change. A case that we saw: train 880 from
    Short Hills at 6:10 PM to Hoboken at 6:45 PM, then a bus and a subway, to
    Penn Station at 7:27 PM. The rail leg gave a 35-minute trip.

    The function starts at the end, because walks have a null
    ``offStopTime``, and so does the extra marker leg when the planner adds
    one.
    """
    for leg in reversed(trip.get("legs") or ()):
        if time := (leg.get("offStopTime") or "").strip():
            return time
    return None


def _transport_legs(trip: dict[str, Any]) -> int:
    """Count the legs of a trip that you ride.

    This is not ``len(rail_legs)``. The function must count a change from a
    train to PATH or to a bus as a change, and neither adds a rail leg.

    The function does not count two types of leg. You do not ride a walk.
    Also, the planner adds an extra marker leg with no
    ``offStopDescription``. The function finds it by that field, not by a null
    block, because we saw a real subway leg with a block of ``""``.
    """
    return sum(
        1
        for leg in trip.get("legs") or ()
        if leg.get("routeType") != WALK_ROUTE_TYPE
        and leg.get("offStopDescription") is not None
    )


def parse_trip(trip: dict[str, Any], reference: datetime) -> ScheduledTrip | None:
    """Make a :class:`.ScheduledTrip` from one planner trip.

    Only commuter rail legs give train IDs. Trips can have walks and PATH
    legs, and PATH uses block IDs from a different ID system. The planner also
    adds an extra marker leg with a null block, and the function ignores it.

    But the *times* come from the whole trip. See :func:`_terminal_time`.

    :return: ``None`` when the trip has no rail leg. This occurs for results
        that are only walks or only PATH.
    """
    rail_legs = [
        leg
        for leg in trip.get("legs") or ()
        if leg.get("routeType") == RAIL_ROUTE_TYPE and (leg.get("block") or "").strip()
    ]
    if not rail_legs:
        return None

    departure = resolve_time(rail_legs[0].get("onStopTime"), reference)
    arrival = resolve_time(_terminal_time(trip), reference)
    if departure is None or arrival is None:
        return None

    # For a trip that goes past midnight, the arrival gets the date of the day
    # before, because the code reads each time separately from the same
    # reference.
    if arrival < departure:
        arrival += timedelta(days=1)

    train_ids = tuple(leg["block"].strip() for leg in rail_legs)
    return ScheduledTrip(
        transport_legs=_transport_legs(trip),
        train_id=train_ids[0],
        departure=departure,
        arrival=arrival,
        duration=(trip.get("duration") or "").strip(),
        train_ids=train_ids,
    )


def parse_trips(
    payload: list[dict[str, Any]] | None,
    reference: datetime,
) -> tuple[ScheduledTrip, ...]:
    """Make trips from a trip planner response."""
    return tuple(
        trip
        for item in payload or ()
        if (trip := parse_trip(item, reference)) is not None
    )


# The board names lines by title ("Morristown Line"), the alert feed by code
# ("MNE"), and getTrainLines has both a title and a code. The titles are the
# same as in getTrainLines for 12 of the 13 rail lines. The exception is the
# M&E main line: the board says "Morristown Line", and getTrainLines says
# "Morris & Essex Line".
_LINE_TITLE_ALIASES = {
    "morristown line": "MNE",
}


def line_code_for_title(
    title: str,
    lines: Iterable[RailLine],
) -> str | None:
    """Change a line title from the board into a timetable line code.

    :return: The line code, or ``None`` when the title is not known. For
        ``None``, callers must keep all alerts, because a missed delay alert
        is worse than an extra alert.
    """
    if not title:
        return None

    folded = title.strip().casefold()
    for line in lines:
        if line.title.casefold() == folded:
            return line.abbreviation
    return _LINE_TITLE_ALIASES.get(folded)


def alert_line_codes(
    titles: Iterable[str],
    lines: Iterable[RailLine],
) -> frozenset[str]:
    """Return the alert feed codes for a set of board line titles.

    Some alert feed codes cover more than one line. So ``MNE`` alerts cover a
    Gladstone Branch train (``MNEG``).

    :return: The codes to compare with alerts. **Empty means "do not
        filter"**. This occurs when the function could not find any title.
    """
    resolved = set()
    line_list = list(lines)
    for title in titles:
        code = line_code_for_title(title, line_list)
        if code is None:
            continue
        resolved.add(code)
        # Change to the code that the alert feed uses for the group of
        # lines.
        resolved.update(
            umbrella for umbrella, covered in _LINE_UMBRELLAS.items() if code in covered
        )
    return frozenset(resolved)


def parse_stops(
    payload: list[dict[str, Any]] | None,
    reference: datetime,
) -> tuple[Stop, ...]:
    """Make the stop list of a train.

    The function removes rows with no usable name. The code cannot count a
    stop that it cannot identify, and if it kept the row, each "stops away"
    value would be wrong by one.
    """
    stops: list[Stop] = []
    for item in payload or ():
        name = (item.get("name") or "").strip()
        if not name:
            continue
        stops.append(
            Stop(
                name=name,
                scheduled=resolve_time(item.get("time"), reference),
                departed=bool(item.get("departed")),
                status=parse_status(item.get("status")),
            )
        )
    return tuple(stops)
