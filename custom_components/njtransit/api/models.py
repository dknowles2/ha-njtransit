"""Data models for the NJ Transit API.

The values that this endpoint uses are not documented, and we assume that the
lists are not complete. So all enums here have an ``UNKNOWN`` member, and the
dataclasses keep the original value from the API with the parsed value.
Nothing in this module raises an error for a value that it does not know.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum


class TrainStatus(StrEnum):
    """Departure status in a standard form.

    The API does not use case consistently: ``Cancelled`` and ``CANCELLED``
    both occur in one response. So the code compares without case, and an
    unknown value becomes :attr:`UNKNOWN`. It does not raise an error.
    """

    ON_TIME = "on_time"
    DELAYED = "delayed"
    CANCELLED = "cancelled"
    BOARDING = "boarding"
    ALL_ABOARD = "all_aboard"
    DEPARTED = "departed"
    UNKNOWN = "unknown"


class CrowdLevel(StrEnum):
    """How full a car is, decoded from the color code on the board."""

    LIGHT = "light"
    MODERATE = "moderate"
    HEAVY = "heavy"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Car:
    """One rail car of a train."""

    number: str
    """The car number, for example ``5558``."""

    color: str
    """The original hex color from the board, kept for unknown values."""

    level: CrowdLevel
    """How full the car is."""

    position: str
    """``Front``, ``Middle`` or ``Back``."""


@dataclass(frozen=True)
class Departure:
    """One row of the departure board of a station."""

    train_id: str
    """Train identifier. It is a string, not a number: Trenton has Amtrak
    trains with IDs such as ``A79``."""

    scheduled: datetime
    """Scheduled departure, with a time zone."""

    destination: str
    """The destination text shown on the train, for example ``New York -SEC``.
    The short forms are not always the same."""

    line: str
    """Line name in plain words, for example ``Morristown Line``."""

    line_abbreviation: str
    """Line code as the board gives it, for example ``M&E``."""

    status: TrainStatus
    """Status in a standard form."""

    status_raw: str
    """The status text of the board, for example ``in 21 Min``. Empty when
    there is no live data yet."""

    track: str | None = None
    """Platform, when the board shows one."""

    signaled_track: str | None = None
    """The platform where the signal system shows this train.

    Only the RailData source can fill this, and only at stations that have a
    track circuit decoder (SPEC §2.9). It is separate from :attr:`track`, and
    the code does not use it when :attr:`track` is missing. The board is the
    official answer, and scripts measure the signal against it. So no code
    here treats a signaled platform as a board posting. Code that wants one
    answer reads :attr:`track_source`."""

    delay_minutes: int | None = None
    """Minutes late, or ``None`` when the board has no live data yet.
    ``None`` and ``0`` do not mean the same thing."""

    inline_message: str | None = None
    """A note about this train on the board, if there is one."""

    cars: tuple[Car, ...] = ()
    """The cars of the train, with their crowding, when known. Empty for most
    rows, because the board gives it only for trains that leave soon."""

    @property
    def track_source(self) -> str | None:
        """Return the source of the best platform value that is available.

        ``"board"`` when the station shows a track, ``"signaled"`` when only
        the signal system shows the train at a platform, and ``None`` when
        neither does. The board always has priority when it has a value, also
        if the signal is different. The board is the official answer, and the
        platform signs show the same value.
        """
        if self.track:
            return "board"
        if self.signaled_track:
            return "signaled"
        return None

    @property
    def best_track(self) -> str | None:
        """Return the platform to show: from the board first, then the signal."""
        return self.track or self.signaled_track

    @property
    def status_text(self) -> str:
        """Return one phrase, in plain words, for the status of this train.

        ``status`` and ``delay_minutes`` are separate fields, and you need
        both. The enum cannot tell *how* late the train is, and the delay is
        ``None`` for a cancelled train. All code that shows a status must
        combine them. So this property combines them one time, and other code
        does not have to.

        Empty when the board has no live data yet. This is normal for
        departures more than about an hour away. It is not ``"On time"``, on
        purpose: if nothing is known, that does not mean that the train is on
        time.
        """
        if self.status is TrainStatus.CANCELLED:
            return "Cancelled"
        if self.delay_minutes:
            return f"{self.delay_minutes} min late"
        if self.status is TrainStatus.BOARDING:
            return "Boarding"
        if self.status is TrainStatus.ALL_ABOARD:
            return "All aboard"
        if self.status is TrainStatus.DEPARTED:
            return "Departed"
        if self.delay_minutes == 0:
            return "On time"
        return ""

    @property
    def crowding(self) -> CrowdLevel:
        """Return the most crowded level of all the cars in the train."""
        if not self.cars:
            return CrowdLevel.UNKNOWN
        order = (
            CrowdLevel.UNKNOWN,
            CrowdLevel.LIGHT,
            CrowdLevel.MODERATE,
            CrowdLevel.HEAVY,
        )
        return max((car.level for car in self.cars), key=order.index)


@dataclass(frozen=True)
class DepartureBoard:
    """The board of a station, and the messages for the whole station."""

    station: str
    """The station title used in the request for this board."""

    departures: tuple[Departure, ...] = ()
    """The next departures, in the order that the board gave them."""

    banner_message: str | None = None
    """Banner for the whole station, if there is one."""

    fullscreen_message: str | None = None
    """Full-screen message for the whole station, if there is one."""


@dataclass(frozen=True)
class SystemAlert:
    """One service alert from the system status feed."""

    line_abbreviation: str
    """Line code. Note that one code can cover more than one line: ``MNE`` is
    for the Morristown Line and the Gladstone Branch."""

    message: str
    """Alert text, with no formatting."""

    service: str
    """``Rail``, ``Light Rail`` or ``Bus``."""

    is_advisory: bool
    """``True`` for planned advisories (track work, service for an event),
    ``False`` for live problems. We found this meaning from
    ``advisoryAlert``. It is not documented."""

    train_ids: frozenset[str] = field(default_factory=frozenset)
    """The train IDs that the message text names. The code finds them with a
    guess from the text. Empty for line alerts that name no train."""

    message_html: str | None = None
    """The text with HTML formatting, if the API gives it."""

    url: str | None = None
    """Link to a full advisory page, if the API gives it."""


@dataclass(frozen=True)
class Station:
    """A rail station from the official station list."""

    title: str
    """The name to show. The board and the trip planner both accept it. It is
    not unique, because some stations have more than one title."""

    penta_id: str
    """Two-letter identifier that does not change, for example ``RT`` for
    Short Hills. This is the key. Titles are only for display."""

    accessible: bool | None = None
    """Whether the station is accessible, if the API says."""


@dataclass(frozen=True)
class NearbyStation:
    """A station near a location, and its distance."""

    title: str
    """Station name as the location search gives it, for example ``Short
    Hills``.

    It is shorter than the official titles that the config flow uses
    (``Short Hills Station``). This is a fifth set of names. Match on
    :attr:`penta_id`, which is the same identifier as in the official
    list."""

    penta_id: str
    """Two-letter identifier that does not change, for example ``RT``."""

    metres: float
    """Distance from the location in the request. The API gives feet. The
    parser changes the value, so no other code has to remember the unit."""


@dataclass(frozen=True)
class RailLine:
    """A rail line."""

    id: str
    """UUID from the API."""

    title: str
    """Name to show, for example ``Morris & Essex Line``."""

    abbreviation: str
    """Line code, for example ``MNE``."""


@dataclass(frozen=True)
class ScheduledTrip:
    """One scheduled trip between two stations.

    It comes from the trip planner, which gives only timetable data and no
    live data.
    """

    train_id: str
    """The train of the first rail leg, which is the train to get on."""

    departure: datetime
    """Scheduled departure from the origin, with a time zone."""

    arrival: datetime
    """Scheduled arrival at the destination, with a time zone."""

    duration: str
    """The duration text from the API, for example ``39 min``."""

    train_ids: tuple[str, ...] = ()
    """All rail trains in the trip, in order. More than one item when the
    trip has a change of train."""

    transport_legs: int = 1
    """The legs that you ride, in all modes. Walks and the planner's extra
    marker leg do not count.

    This is different from ``len(train_ids)``, which counts only rail. A trip
    by train to Hoboken and then by PATH has one train and two transport
    legs. It is not a direct trip."""

    @property
    def has_transfer(self) -> bool:
        """Whether you must change vehicles on this trip.

        This is not ``len(train_ids) > 1``, on purpose. That test would see a
        change from a train to PATH or to a bus as no change, because neither
        adds a rail leg.
        """
        return self.transport_legs > 1


@dataclass(frozen=True)
class Stop:
    """One station on the trip of a train."""

    name: str
    """Station name as the stop list gives it, for example ``Short Hills``.

    This is a fourth set of names. It is shorter than the official titles that
    the config flow uses (``Short Hills Station``), and shorter than the
    destination text on the board. Do not require an exact match."""

    scheduled: datetime | None
    """Scheduled time at this stop, with a time zone. ``None`` if not readable."""

    departed: bool
    """Whether the train has left this stop."""

    status: TrainStatus
    """Status at this stop. ``Delayed`` on one stop and ``OnTime`` on the
    others is normal, because it is for that stop, not for the whole trip."""


@dataclass(frozen=True)
class TrainRun:
    """Where a train is on its route.

    It comes from the stop list. This is the only feed that tells where a train
    *is*, not when it is due.
    """

    train_id: str
    stops: tuple[Stop, ...] = ()

    @property
    def last_departed(self) -> Stop | None:
        """Return the last stop that the train left."""
        departed = [stop for stop in self.stops if stop.departed]
        return departed[-1] if departed else None

    @property
    def next_stop(self) -> Stop | None:
        """Return the next stop of the train."""
        return next((stop for stop in self.stops if not stop.departed), None)

    def stops_until(self, station: str) -> int | None:
        """Return how many stops are left before ``station``.

        Zero means that the train is between the last stop and this one: it
        is the next stop. ``None`` when the station is not on this trip, or the
        train has already gone past it.
        """
        remaining = [stop for stop in self.stops if not stop.departed]
        for index, stop in enumerate(remaining):
            if _same_station(stop.name, station):
                return index
        return None

    def due_at(self, station: str) -> datetime | None:
        """Return the scheduled time at ``station``, if it is on this trip."""
        for stop in self.stops:
            if _same_station(stop.name, station):
                return stop.scheduled
        return None

    def minutes_late(self, now: datetime) -> int | None:
        """Estimate how late this train is.

        This uses only the stop list, because no other data is available after
        the train leaves. The departure board removes a train when it leaves,
        and a terminal never shows a delay (SPEC §3.8). The stop list still
        tells which stop is next and when the train was due there. So if the
        train is late to a stop, the delay is at least that much.

        The estimate is never less than this, on purpose. If a train is two
        minutes from a stop that is due in five minutes, the delay is zero,
        not early. To say that a train will make up time is a guess. This
        number goes into an arrival estimate that a person reads while they
        stand on a platform.
        """
        upcoming = self.next_stop
        if upcoming is None or upcoming.scheduled is None:
            return None
        return max(0, int((now - upcoming.scheduled).total_seconds() // 60))

    def eta_at(self, station: str, now: datetime) -> datetime | None:
        """Return when this train will probably get to ``station``.

        This is the scheduled arrival plus the delay now. When there is a
        problem, the schedule alone is wrong, and that is exactly when people
        look.
        """
        due = self.due_at(station)
        late = self.minutes_late(now)
        if due is None or late is None:
            # No next stop means that the trip is over, and a train that has
            # arrived has no arrival to estimate. If the code used the
            # timetable here, it would show an old countdown to a person who
            # is already on the platform. It would also treat "delay not
            # known" as "on time", with no warning. This module exists to
            # prevent exactly that.
            return None
        return due + timedelta(minutes=late)


def _same_station(stop_name: str, station: str) -> bool:
    """Compare a name from the stop list with a configured station title.

    The stop list says ``Short Hills``. The config flow stores ``Short Hills
    Station``. One is not always at the start of the other, so compare the
    important words that both forms have.

    The code removes ``penn`` and the general endings. ``penn`` does not tell
    New York Penn from Newark Penn. If it stayed, a stop named only ``Penn
    Station`` would match both. The destination filter uses the same list of
    words to ignore, for the same reason.
    """
    trim = {"station", "terminal", "the", "penn"}

    def words(value: str) -> set[str]:
        return {word for word in re.findall(r"[a-z0-9]+", value.casefold())} - trim

    stop_words = words(stop_name)
    return bool(stop_words) and stop_words <= words(station)
