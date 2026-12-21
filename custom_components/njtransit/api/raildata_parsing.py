"""Change RailData responses into the models in :mod:`.models`.

RailData is the documented API that DepartureVision uses. So its board rows
use the same words as the website: the same line titles, the same ``M&E``
abbreviations and the same status phrases. The same models work with no
translation. The format is different: keys are in upper case, all values are
strings, and times are full timestamps (``14-Sep-2026 09:32:00 PM``), not
clock times only. So this module does not need the guesses about times after
midnight that :mod:`.parsing` makes.

The same two rules as in :mod:`.parsing` apply. No code here raises an error
for an unknown value, and the code keeps the original value from the API
where a model has a field for it.
"""

from __future__ import annotations

import html
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from .circuits import decode_platform
from .models import (
    Car,
    Departure,
    DepartureBoard,
    RailLine,
    ScheduledTrip,
    Station,
    Stop,
    SystemAlert,
    TrainRun,
)
from .parsing import TZ, extract_train_ids, parse_crowd_level, parse_status

_TIMESTAMP_FORMAT = "%d-%b-%Y %I:%M:%S %p"

# The website's alert feed names lines by a code (`MNE`, `NEC`). The entity
# layer matches board titles to these codes through `getTrainLines`. RailData
# names lines by their long titles. So this module gives both parts: the line
# list that a RailData client reports, and a map from the titles in its
# messages to the same codes. Because both sources use the same codes, one
# alert sensor works for both.
LINES: tuple[RailLine, ...] = (
    RailLine(id="AC", title="Atlantic City Rail Line", abbreviation="ATLC"),
    RailLine(id="BC", title="Bergen County Line", abbreviation="MNBN"),
    RailLine(id="GS", title="Gladstone Branch", abbreviation="MNEG"),
    RailLine(id="ML", title="Main Line", abbreviation="MNBN"),
    RailLine(id="MC", title="Montclair-Boonton Line", abbreviation="BNTN"),
    RailLine(id="ME", title="Morris & Essex Line", abbreviation="MNE"),
    RailLine(id="NC", title="North Jersey Coast Line", abbreviation="NJCL"),
    RailLine(id="NE", title="Northeast Corridor", abbreviation="NEC"),
    RailLine(id="PV", title="Pascack Valley Line", abbreviation="PASC"),
    RailLine(id="PR", title="Princeton Branch", abbreviation="PRIN"),
    RailLine(id="RV", title="Raritan Valley Line", abbreviation="RARV"),
)
"""Rail lines as in the RailData appendix, with the website's codes."""

_ALERT_CODES: dict[str, str] = {
    "atlantic city line": "ATLC",
    "atlantic city rail line": "ATLC",
    "bergen county line": "MNBN",
    "main line": "MNBN",
    "main-bergen county line": "MNBN",
    "port jervis line": "MNBN",
    "gladstone branch": "MNEG",
    "me line": "MNE",
    "morris & essex line": "MNE",
    "morristown line": "MNE",
    "montclair-boonton line": "BNTN",
    "montclair boonton line": "BNTN",
    "north jersey coast line": "NJCL",
    "northeast corridor": "NEC",
    "northeast corridor line": "NEC",
    "pascack valley line": "PASC",
    "princeton branch": "PRIN",
    "raritan valley line": "RARV",
}

# Appendix II of the RailData documentation. At a few stations, the feed
# gives the railroad's own track number, and the public signs show something
# different. The first key is the station code, and the second key is the
# value that the feed sends.
_TRACK_TRANSLATIONS: dict[str, dict[str, str]] = {
    "ON": {"single": "1"},
    "MP": {"2": "1"},
    "UV": {"b": "2", "single": "1"},
    "NA": {"0": "A"},
    "TS": {"4": "E", "2": "F", "3": "H", "1": "G"},
    "ST": {"single": "S"},
}

# A trip cannot start at a stop where the train does not let passengers on,
# or at the last stop of the train. See Appendix III and IV of the
# documentation.
_DISCHARGE_ONLY_STOP_CODES = frozenset({"D"})
_ORIGINATES = "0"
_TERMINATES = "2"

# No trip on this railroad takes longer. The 27-hour period of the schedule
# can contain two runs of one train number, one day apart. Without this
# limit, the join would pair this morning's departure with tomorrow
# morning's.
_LONGEST_JOURNEY = timedelta(hours=6)


def parse_timestamp(value: str | None) -> datetime | None:
    """Parse a RailData timestamp like ``14-Sep-2026 09:32:00 PM``.

    :return: A datetime in the time zone of the railroad, or ``None`` when the
        value is empty or cannot be read.
    """
    if not value or not value.strip():
        return None
    try:
        # DTZ007: no time zone, on purpose. The feed has no time zone. All
        # times that NJ Transit publishes are Eastern, and the code adds the
        # zone below.
        naive = datetime.strptime(" ".join(value.split()), _TIMESTAMP_FORMAT)
    except ValueError:
        return None
    return naive.replace(tzinfo=TZ)


def _text(item: dict[str, Any], key: str) -> str:
    """Return a string field with no spaces at the ends. Accept null values."""
    value = item.get(key)
    return str(value).strip() if value is not None else ""


def _seconds(value: str | None) -> int | None:
    """Parse a number in a string field. Accept empty values."""
    if value is None:
        return None
    try:
        return int(str(value).strip())
    except ValueError:
        return None


def translate_track(station_code: str, track: str) -> str:
    """Return the track number as the platform signs show it."""
    return _TRACK_TRANSLATIONS.get(station_code.upper(), {}).get(
        track.casefold(), track
    )


def parse_delay(status_raw: str, sec_late: str | None) -> int | None:
    """Return how many minutes late a departure is.

    ``SEC_LATE`` has a value in all rows, also in rows that have no live data
    yet, where it is ``0`` or ``-60``. Those rows have an empty status, and
    for them the answer is ``None``: nothing is known, and that does not mean
    that the train is on time. The value is rounded down to whole minutes,
    and is never less than zero. This gives the same value as the website's
    countdown calculation for the same train.
    """
    if not status_raw:
        return None
    seconds = _seconds(sec_late)
    if seconds is None:
        return None
    return max(0, seconds // 60)


def parse_cars(capacity: Iterable[dict[str, Any]] | None) -> tuple[Car, ...]:
    """Make the list of cars from the ``CAPACITY`` block of a board row.

    The block is a list of vehicles. Each vehicle has sections, and each
    section has cars. The website removes the vehicle level, and this
    function does too.
    """
    cars: list[Car] = []
    for vehicle in capacity or ():
        for section in vehicle.get("SECTIONS") or ():
            position = _text(section, "SECTION_POSITION")
            for car in section.get("CARS") or ():
                color = _text(car, "CUR_CAPACITY_COLOR")
                cars.append(
                    Car(
                        number=_text(car, "CAR_NO"),
                        color=color,
                        level=parse_crowd_level(color),
                        position=position,
                    )
                )
    return tuple(cars)


def parse_departure(item: dict[str, Any], station_code: str) -> Departure | None:
    """Make a :class:`.Departure` from one board row.

    :return: ``None`` when the row has no train ID, or has a departure time
        that cannot be read. Such a row is not useful to show.
    """
    train_id = _text(item, "TRAIN_ID")
    scheduled = parse_timestamp(item.get("SCHED_DEP_DATE"))
    if not train_id or scheduled is None:
        return None

    status_raw = _text(item, "STATUS")
    track = _text(item, "TRACK")
    inline = _text(item, "INLINEMSG")

    return Departure(
        train_id=train_id,
        scheduled=scheduled,
        destination=_text(item, "DESTINATION"),
        line=_text(item, "LINE"),
        line_abbreviation=_text(item, "LINEABBREVIATION"),
        status=parse_status(status_raw),
        status_raw=status_raw,
        track=translate_track(station_code, track) if track else None,
        delay_minutes=parse_delay(status_raw, item.get("SEC_LATE")),
        inline_message=inline or None,
        cars=parse_cars(item.get("CAPACITY")),
    )


def _messages_of_type(
    messages: Iterable[dict[str, Any]] | None, kind: str
) -> str | None:
    """Join the station messages of one ``MSG_TYPE``, or ``None``."""
    texts = [
        _text(message, "MSG_TEXT")
        for message in messages or ()
        if _text(message, "MSG_TYPE").casefold() == kind and _text(message, "MSG_TEXT")
    ]
    return "\n".join(texts) or None


def parse_board(
    station: str,
    station_code: str,
    payload: dict[str, Any] | None,
) -> DepartureBoard:
    """Make a :class:`.DepartureBoard` from a ``getTrainSchedule`` response.

    :param station: The title used in the request for the board. The model
        keeps it, so it is the same as the key of the caller, and not the
        feed's spelling of the name.
    :param station_code: The two-character code of the station, for the
        track translations that a few stations need.
    """
    payload = payload or {}
    departures = [
        departure
        for item in payload.get("ITEMS") or ()
        if (departure := parse_departure(item, station_code)) is not None
    ]
    messages = payload.get("STATIONMSGS")
    return DepartureBoard(
        station=station,
        departures=tuple(departures),
        banner_message=_messages_of_type(messages, "banner"),
        fullscreen_message=_messages_of_type(messages, "fullscreen"),
    )


def _scopes(value: str | None) -> list[str]:
    """Split a ``MSG_LINE_SCOPE`` such as ``*North Jersey Coast Line,*Main Line``."""
    if not value:
        return []
    return [
        part.strip().lstrip("*").strip()
        for part in value.split(",")
        if part.strip().lstrip("*").strip()
    ]


def parse_alert_codes(line_scope: str | None) -> frozenset[str]:
    """Return the alert feed codes for the line scope of a message.

    The function removes unknown titles, and does not keep them. An unknown
    code would match no board line, and if the function kept it, the
    diagnostics would make it look like the alert feed had a new line.
    """
    return frozenset(
        code
        for scope in _scopes(line_scope)
        if (code := _ALERT_CODES.get(scope.casefold())) is not None
    )


def parse_messages(payload: list[dict[str, Any]] | None) -> tuple[SystemAlert, ...]:
    """Make alerts from a ``getStationMSG`` response.

    The function makes one alert for each line in the scope of the message.
    The website's feed also repeats an alert for more than one line one time
    for each line. So the alert sensors of each commute filter both sources
    in the same way. The function keeps a message with no line scope (a
    station banner) with an empty line code, which the sensors read as "all
    lines".

    All messages here are live messages. RailData has no flag for planned
    advisories. So ``is_advisory`` is always ``False``, and the advisories
    sensor stays at zero for this source (SPEC §2.9).
    """
    alerts: list[SystemAlert] = []
    seen: set[tuple[str, str]] = set()
    for item in payload or ():
        message = html.unescape(_text(item, "MSG_TEXT"))
        if not message:
            continue
        rich = _text(item, "MSG_RICHTEXT")
        url = _text(item, "MSG_URL")
        codes = sorted(parse_alert_codes(item.get("MSG_LINE_SCOPE"))) or [""]
        for code in codes:
            if (code, message) in seen:
                continue
            seen.add((code, message))
            alerts.append(
                SystemAlert(
                    line_abbreviation=code,
                    message=message,
                    service="Rail",
                    is_advisory=False,
                    train_ids=extract_train_ids(message),
                    message_html=rich or None,
                    url=url or None,
                )
            )
    return tuple(alerts)


def parse_stations(payload: list[dict[str, Any]] | None) -> tuple[Station, ...]:
    """Make the station list from ``getStationList``."""
    stations = []
    for item in payload or ():
        title = _text(item, "STATIONNAME")
        code = _text(item, "STATION_2CHAR").upper()
        if not title or not code:
            continue
        accessible = _text(item, "WHEELCHAIR_ACCESSIBLE").casefold()
        stations.append(
            Station(
                title=title,
                penta_id=code,
                accessible=(accessible == "true") if accessible else None,
            )
        )
    return tuple(stations)


def parse_stops(payload: list[dict[str, Any]] | None) -> tuple[Stop, ...]:
    """Make the stop list of a train from ``getTrainStopList``.

    ``DEP_TIME`` is the scheduled time, and ``TIME`` is the estimate of the
    feed. :class:`.TrainRun` needs the scheduled time. It measures the delay
    as how much later than the schedule the train is at the next stop. An
    estimate that already includes the delay would always look on time.
    """
    stops: list[Stop] = []
    for item in payload or ():
        name = _text(item, "STATIONNAME")
        if not name:
            continue
        stops.append(
            Stop(
                name=name,
                scheduled=parse_timestamp(item.get("DEP_TIME"))
                or parse_timestamp(item.get("TIME")),
                departed=_text(item, "DEPARTED").casefold() == "yes",
                status=parse_status(_text(item, "STOP_STATUS")),
            )
        )
    return tuple(stops)


def parse_train_run(train_id: str, payload: dict[str, Any] | None) -> TrainRun:
    """Make a :class:`.TrainRun` from ``getTrainStopList``."""
    payload = payload or {}
    return TrainRun(
        train_id=_text(payload, "TRAIN_ID") or train_id,
        stops=parse_stops(payload.get("STOPS")),
    )


@dataclass(frozen=True)
class ScheduleCall:
    """One scheduled stop of one train at one station."""

    train_id: str
    departs: datetime
    """Scheduled departure from this station."""
    arrives: datetime
    """Scheduled arrival, calculated from the departure and the stop time."""
    destination: str
    line: str
    position: str
    """``0`` starts here, ``1`` stops here, ``2`` ends here."""
    stop_code: str

    @property
    def boardable(self) -> bool:
        """Whether a passenger can get on the train at this stop."""
        return (
            self.position != _TERMINATES
            and self.stop_code not in _DISCHARGE_ONLY_STOP_CODES
        )

    @property
    def reachable(self) -> bool:
        """Whether a passenger can get off this train here."""
        return self.position != _ORIGINATES


def parse_schedule(
    station_code: str, payload: list[dict[str, Any]] | None
) -> tuple[ScheduleCall, ...]:
    """Make the day of a station from ``getStationSchedule``.

    The endpoint answers with a list of stations, with one item when you ask
    for one station. The function finds the block for the requested code. It
    does not assume that this block is first.
    """
    calls: list[ScheduleCall] = []
    for block in payload or ():
        if _text(block, "STATION_2CHAR").upper() != station_code.upper():
            continue
        for item in block.get("ITEMS") or ():
            train_id = _text(item, "TRAIN_ID")
            departs = parse_timestamp(item.get("SCHED_DEP_DATE"))
            if not train_id or departs is None:
                continue
            dwell = _seconds(item.get("DWELL_TIME")) or 0
            calls.append(
                ScheduleCall(
                    train_id=train_id,
                    departs=departs,
                    arrives=departs - timedelta(seconds=max(0, dwell)),
                    destination=_text(item, "DESTINATION"),
                    line=_text(item, "LINE"),
                    position=_text(item, "STATION_POSITION"),
                    stop_code=_text(item, "STOP_CODE").upper(),
                )
            )
    return tuple(sorted(calls, key=lambda call: call.departs))


def join_schedules(
    origin: Iterable[ScheduleCall], destination: Iterable[ScheduleCall]
) -> tuple[ScheduledTrip, ...]:
    """Return the direct trains in the days of two stations.

    A train that stops at both is a trip, if passengers can get on at the
    origin and the train gets to the destination later. This gives only
    direct trains. A trip with a change needs a planner, and RailData does
    not have one. SPEC §2.7 applies this filter to the website's trips too.
    If no direct train runs, the result is empty, and the route coordinator
    uses label matching. So a commute between two branches does not become
    empty with no warning.
    """
    arrivals: dict[str, list[ScheduleCall]] = {}
    for call in destination:
        arrivals.setdefault(call.train_id, []).append(call)

    trips: list[ScheduledTrip] = []
    for call in origin:
        if not call.boardable:
            continue
        later = [
            arrival
            for arrival in arrivals.get(call.train_id, ())
            if arrival.reachable
            and call.departs < arrival.arrives <= call.departs + _LONGEST_JOURNEY
        ]
        if not later:
            continue
        arrival = min(later, key=lambda found: found.arrives)
        minutes = round((arrival.arrives - call.departs).total_seconds() / 60)
        trips.append(
            ScheduledTrip(
                train_id=call.train_id,
                departure=call.departs,
                arrival=arrival.arrives,
                duration=f"{minutes} min",
                train_ids=(call.train_id,),
                transport_legs=1,
            )
        )
    return tuple(sorted(trips, key=lambda trip: trip.departure))


@dataclass(frozen=True)
class Sighting:
    """Where the signal system last showed a train."""

    train_id: str
    platform: str | None
    """The public platform, when the circuit is at the requested station.
    ``None`` means that the train was seen at a place that is not a platform
    there (the tracks outside the station, a switch, a different station, the
    yard). That is not the same as not seen."""
    scheduled: datetime | None
    """The scheduled departure of the train from its origin. The code uses
    it to match a sighting to a board row, and not to yesterday's train with
    the same number."""

    def matches(self, train_id: str, scheduled: datetime) -> bool:
        """Whether this sighting is for the given board row."""
        return self.train_id == train_id and (
            self.scheduled is None or self.scheduled == scheduled
        )


def parse_sightings(
    station_code: str, payload: list[dict[str, Any]] | None
) -> tuple[Sighting, ...]:
    """Return where ``getVehicleData`` shows each train that it knows.

    The function returns all trains in the feed. A train has a platform only
    when its circuit is at the requested station. The function keeps the
    trains seen at other places, because "seen at a different place" is
    useful data. A train that was at platform 3 and is now on a switch has
    left the platform. A train that is no longer in the feed has not
    moved.
    """
    sightings: list[Sighting] = []
    for item in payload or ():
        train_id = _text(item, "ID")
        if not train_id:
            continue
        sightings.append(
            Sighting(
                train_id=train_id,
                platform=decode_platform(station_code, _text(item, "ICS_TRACK_CKT")),
                scheduled=parse_timestamp(item.get("SCHED_DEP_TIME")),
            )
        )
    return tuple(sightings)
