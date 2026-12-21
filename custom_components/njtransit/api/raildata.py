"""Client for NJ Transit's RailData API.

RailData is the documented API that DepartureVision uses, and it needs a
registered account: ``https://raildata.njtransit.com/api/TrainData``. Each
call is a form POST with a token. ``getToken`` gives the token for the
username and password of a developer account. This API is more reliable than
the website's GraphQL endpoint: it is documented, it has versions, and NJ
Transit promises to keep it compatible. It also gives one thing that the
website cannot: ``getVehicleData``, the signal system's data about where each
train is. At New York Penn, this tells which platform a departure will leave
from about ten minutes before the board does (SPEC §2.9).

Three limits from the documentation control the design:

* **You can call ``getToken`` ten times a day**, and a token is valid for 24
  hours. So the client keeps the token in memory *and* gives it to a store
  that the caller supplies, which keeps it after a restart. The client asks
  for a new token only when the token is one day old, or when the API says
  that it is not valid. If Home Assistant restarts eleven times in one day,
  it must not lock itself out until midnight.
* **You can call ``getStationSchedule`` five times a day.** It is the only
  source of the full day of a station, which the route coordinator needs. So
  the client keeps each station-day in the same store, and never downloads
  it two times. Two commutes between the same two stations cost two calls a
  day, also with restarts.
* **Live-data calls have a limit of 40,000 a day.** One board poll each
  minute is 1,440 calls. A signal poll with it makes this two times larger.
  That is well below the limit, but do not poll faster than the feed
  updates.

Only this object holds the credentials. This module never logs them, never
puts them in an exception message, and never writes them to any place. The
integration keeps them in the config entry, as Home Assistant does for the
credentials of all integrations.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Any, Protocol

import aiohttp

from .circuits import has_decoder
from .exceptions import (
    NJTransitAPIError,
    NJTransitAuthError,
    NJTransitConnectionError,
    NJTransitError,
    NJTransitNotFoundError,
    NJTransitQuotaError,
)
from .models import (
    Departure,
    DepartureBoard,
    RailLine,
    ScheduledTrip,
    Station,
    SystemAlert,
    TrainRun,
    _same_station,
)
from .parsing import now_local
from .raildata_parsing import (
    LINES,
    ScheduleCall,
    Sighting,
    join_schedules,
    parse_board,
    parse_messages,
    parse_schedule,
    parse_sightings,
    parse_stations,
    parse_train_run,
)

_LOGGER = logging.getLogger(__name__)

ENDPOINT = "https://raildata.njtransit.com/api/TrainData"

DEFAULT_TIMEOUT = 30.0
MAX_RESPONSE_BYTES = 10 * 1024 * 1024

# A token is valid for 24 hours. The client gets a new one an hour early, so
# that a poll does not use an expired token and need a second try.
TOKEN_LIFETIME = timedelta(hours=23)

# How long the client uses the station list before it downloads it again.
# New stations open only after many years.
STATION_LIST_LIFETIME = timedelta(hours=24)

# The client removes station-days older than this from the store. It keeps
# yesterday, because a service day continues after midnight (SPEC §2.9).
SCHEDULE_RETENTION = timedelta(days=1)

_STORE_TOKEN = "token"
_STORE_SCHEDULES = "schedules"

_CODE_RE = re.compile(r"^[A-Z]{2}$")


class RailDataStore(Protocol):
    """Where the client keeps the data that it must not download two times.

    The caller gives the store, and the client does not own it. Storage is
    the job of the framework, and this package must not import Home
    Assistant. The integration uses a
    :class:`homeassistant.helpers.storage.Store`. Tests use a dict.
    """

    async def load(self) -> dict[str, Any] | None:
        """Return the last saved data, or ``None`` the first time."""

    async def save(self, data: dict[str, Any]) -> None:
        """Save ``data``, and replace the data saved before."""


class RailDataClient:
    """Talks to NJ Transit's RailData API.

    It has the same methods as :class:`~.client.NJTransitClient` (see
    :class:`~.source.RailSource`), so the integration can use either one.
    """

    def __init__(
        self,
        session: aiohttp.ClientSession,
        username: str,
        password: str,
        store: RailDataStore | None = None,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        endpoint: str = ENDPOINT,
    ) -> None:
        """Initialize the client.

        :param session: The session to use. The caller gives it, and this
            module does not make it, so this module does not depend on the
            lifecycle of a framework.
        :param username: Username of the RailData developer account.
        :param password: Password of the RailData developer account.
        :param store: Where to keep the token and the downloaded schedules
            after a restart. Without a store, they exist only while this
            object exists.
        :param timeout: The timeout for each request, in seconds.
        :param endpoint: The base URL of the API. You can change it for the
            test environment, which NJ Transit tells developers to use
            first.
        """
        self._session = session
        self._username = username
        self._password = password
        self._store = store
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._endpoint = endpoint.rstrip("/")

        self._token: str | None = None
        self._token_issued: datetime | None = None
        self._token_lock = asyncio.Lock()

        self._data: dict[str, Any] | None = None
        self._data_lock = asyncio.Lock()

        self._stations: tuple[Station, ...] = ()
        self._stations_fetched: datetime | None = None
        self._codes: dict[str, str] = {}
        self._schedule_lock = asyncio.Lock()

        self._platforms: dict[tuple[str, str, datetime], str] = {}
        """The last platform where the signal system showed each departure,
        by station, train number and scheduled departure. See
        :meth:`_signaled`."""

    # -- storage -------------------------------------------------------------

    async def _stored(self) -> dict[str, Any]:
        """Return the saved state. Load it the first time."""
        async with self._data_lock:
            if self._data is None:
                loaded = await self._store.load() if self._store else None
                self._data = dict(loaded) if isinstance(loaded, dict) else {}
            return self._data

    async def _persist(self) -> None:
        """Save the state again, if there is a store."""
        if self._store is None:
            return
        async with self._data_lock:
            if self._data is None:
                return
            await self._store.save(self._data)

    # -- tokens --------------------------------------------------------------

    def _token_usable(self, issued: datetime | None) -> bool:
        """Whether a token made at ``issued`` is still good to use."""
        return issued is not None and now_local() - issued < TOKEN_LIFETIME

    async def _token_for_request(self) -> str:
        """Return a token. Request a new one only if the current one is not usable."""
        if self._token and self._token_usable(self._token_issued):
            return self._token

        async with self._token_lock:
            # Check again while the lock is held. A different caller at the
            # same time can have got a new token.
            if self._token and self._token_usable(self._token_issued):
                return self._token

            saved = (await self._stored()).get(_STORE_TOKEN)
            if isinstance(saved, dict):
                issued = _parse_iso(saved.get("issued"))
                value = saved.get("value")
                if isinstance(value, str) and value and self._token_usable(issued):
                    self._token, self._token_issued = value, issued
                    return value

            return await self._request_token()

    async def _request_token(self) -> str:
        """Get a new token with the credentials. This uses one of ten a day."""
        payload = await self._post(
            "getToken", {"username": self._username, "password": self._password}
        )
        if payload is None:
            # The documented answer when the username, password or account
            # is wrong. Do not try again, so this is not a connection error.
            raise NJTransitAuthError("getToken returned nothing for these credentials")
        if not isinstance(payload, dict):
            raise NJTransitAPIError(
                f"getToken returned {type(payload).__name__}, expected an object"
            )
        _raise_for_error_message("getToken", payload)

        if str(payload.get("Authenticated", "")).casefold() != "true":
            raise NJTransitAuthError("RailData rejected the username or password")
        token = payload.get("UserToken")
        if not isinstance(token, str) or not token:
            raise NJTransitAPIError("getToken authenticated but returned no token")

        issued = now_local()
        self._token, self._token_issued = token, issued
        data = await self._stored()
        data[_STORE_TOKEN] = {"value": token, "issued": issued.isoformat()}
        await self._persist()
        _LOGGER.debug("Obtained a new RailData token")
        return token

    async def _discard_token(self, failed_token: str) -> None:
        """Remove a token that the API rejected, if it is still the current one."""
        async with self._token_lock:
            if self._token != failed_token:
                return
            self._token, self._token_issued = None, None
            data = await self._stored()
            if data.pop(_STORE_TOKEN, None) is not None:
                await self._persist()

    async def authenticate(self, *, fresh: bool = False) -> None:
        """Make sure that the credentials work.

        :param fresh: Get a token with the credentials now, also if the
            client has a token that it can use. A stored token does not prove
            that a *new* password is correct. So a config flow uses this.
            Setup does not use it, and uses the token in the store.
        :raise NJTransitAuthError: The credentials do not work.
        :raise NJTransitQuotaError: All of today's token requests are used.
        :raise NJTransitConnectionError: The client could not connect to the
            API.
        """
        if not fresh:
            await self._token_for_request()
            return
        async with self._token_lock:
            await self._request_token()

    # -- transport -----------------------------------------------------------

    async def _post(self, method: str, form: dict[str, str]) -> Any:
        """Send a form with POST, and return the decoded JSON body.

        :raise NJTransitConnectionError: The client could not connect to the
            endpoint, or the answer was not JSON.
        """
        try:
            async with self._session.post(
                f"{self._endpoint}/{method}",
                data=form,
                timeout=self._timeout,
            ) as response:
                # Errors come back as JSON with status 200. So read the body
                # before you decide anything.
                return await _read_json(response, method)
        except aiohttp.ClientError as err:
            raise NJTransitConnectionError(
                f"{method} could not reach the endpoint: {err}"
            ) from err
        except TimeoutError as err:
            raise NJTransitConnectionError(f"{method} timed out") from err
        except ValueError as err:
            raise NJTransitConnectionError(
                f"{method} returned a non-JSON response"
            ) from err

    async def _call(self, method: str, **form: str) -> Any:
        """Run a call that needs a token, and return its data.

        If the API says that a token is not valid, the client removes it and
        gets a new one, one time only. The client raises all other error
        messages with no change. A null body is the documented answer to an
        empty token. The client treats it the same as null data from the
        website: not found.

        :raise NJTransitQuotaError: A daily limit was reached.
        :raise NJTransitAPIError: The API answered with an error message.
        :raise NJTransitNotFoundError: The payload was null.
        """
        token = await self._token_for_request()
        payload = await self._post(method, {**form, "token": token})

        if _error_message(payload) and "invalid token" in _error_message(payload):
            _LOGGER.debug("RailData token rejected; requesting a new one")
            await self._discard_token(token)
            token = await self._token_for_request()
            payload = await self._post(method, {**form, "token": token})

        if isinstance(payload, dict):
            _raise_for_error_message(method, payload)
        if payload is None:
            raise NJTransitNotFoundError(f"{method} returned nothing")
        return payload

    # -- station names -------------------------------------------------------

    def remember(self, title: str, code: str) -> None:
        """Record that ``title`` is station ``code``.

        A config entry stores the title from setup and the two-character
        code. The website uses the same code. If the client gets this pair
        first, it can find a commute that was set up with the website's
        spelling (``Short Hills Station``) with no station list download, and
        without the approximate match below.
        """
        self._codes[title.strip().casefold()] = code.strip().upper()

    async def _code_for(self, station: str) -> str:
        """Find the two-character code for a station title or a code.

        :raise NJTransitNotFoundError: No station matched.
        """
        key = station.strip().casefold()
        if key in self._codes:
            return self._codes[key]
        if _CODE_RE.match(station.strip().upper()):
            return station.strip().upper()

        stations = await self.stations()
        for candidate in stations:
            if candidate.title.casefold() == key:
                self._codes[key] = candidate.penta_id
                return candidate.penta_id
        # The website's list says "Short Hills Station" where this API says
        # "Short Hills". So compare the words that identify the stations.
        for candidate in stations:
            if _same_station(candidate.title, station) and _same_station(
                station, candidate.title
            ):
                self._codes[key] = candidate.penta_id
                return candidate.penta_id
        raise NJTransitNotFoundError(f"RailData does not know a station {station!r}")

    # -- the source interface ------------------------------------------------

    async def system_status(self) -> tuple[SystemAlert, ...]:
        """Return all rail service messages now.

        ``getStationMSG`` with no station and no line gives the whole feed.
        RailData has only live messages, so no message here is a planned
        advisory.
        """
        payload = await self._call("getStationMSG", station="", line="")
        return parse_messages(payload if isinstance(payload, list) else None)

    async def departures(self, station: str) -> DepartureBoard:
        """Return the departure board of a station.

        At a station with a track circuit decoder, the client also reads the
        signal feed. If the feed shows a departure at a platform, the client
        sets that platform as ``signaled_track``. If the signal feed fails,
        the client loses only the signal, never the board. The board is the
        main data, and the signal is extra.

        :param station: A title from :meth:`stations`, a title the client
            was told about with :meth:`remember`, or a two-character code.
        :raise NJTransitNotFoundError: The client did not know the station.
        """
        code = await self._code_for(station)
        payload = await self._call("getTrainSchedule19Rec", station=code, line="")
        if not isinstance(payload, dict):
            raise NJTransitAPIError(
                f"getTrainSchedule19Rec returned {type(payload).__name__}, "
                "expected an object"
            )
        board = parse_board(station, code, payload)
        if not has_decoder(code) or not board.departures:
            return board

        try:
            vehicles = await self._call("getVehicleData")
        except NJTransitError as err:
            _LOGGER.debug("Signaling feed unavailable for %s: %s", station, err)
            sightings: tuple[Sighting, ...] | None = None
        else:
            sightings = parse_sightings(
                code, vehicles if isinstance(vehicles, list) else None
            )

        self._forget_departed(code, board)
        return replace(
            board,
            departures=tuple(
                replace(
                    departure,
                    signaled_track=self._signaled(code, departure, sightings),
                )
                for departure in board.departures
            ),
        )

    def _signaled(
        self,
        code: str,
        departure: Departure,
        sightings: tuple[Sighting, ...] | None,
    ) -> str | None:
        """Return the platform where the signal system shows this train.

        The feed shows only trains that moved in the last five minutes. So a
        train that waits at its platform disappears from the feed, and comes
        back when it starts boarding. For this reason, the client
        *remembers* each platform for each train and trip, and keeps it
        while the train is not in the feed. If the client sees the train at a
        different platform, it uses the new platform. If it sees the train at
        a place that is not a platform, it clears the value, because the
        train has moved away. If the client cannot read the feed, it changes
        nothing.

        The client forgets a platform when the train leaves the board. This
        limits the memory to nineteen rows.
        """
        key = (code, departure.train_id, departure.scheduled)
        if sightings is not None:
            for sighting in sightings:
                if not sighting.matches(departure.train_id, departure.scheduled):
                    continue
                if sighting.platform is None:
                    self._platforms.pop(key, None)
                else:
                    self._platforms[key] = sighting.platform
                break
        return self._platforms.get(key)

    def _forget_departed(self, code: str, board: DepartureBoard) -> None:
        """Forget the platforms of trains that are no longer on this board."""
        current = {(code, d.train_id, d.scheduled) for d in board.departures}
        for key in list(self._platforms):
            if key[0] == code and key not in current:
                del self._platforms[key]

    async def stations(self) -> tuple[Station, ...]:
        """Return the station list, with one row for each station.

        The client keeps it for one day. This list, unlike the website's
        list, has no extra rows for the same station, so it already has one
        entry for each station.
        """
        fetched = self._stations_fetched
        if self._stations and fetched and now_local() - fetched < STATION_LIST_LIFETIME:
            return self._stations
        payload = await self._call("getStationList")
        stations = parse_stations(payload if isinstance(payload, list) else None)
        if not stations:
            raise NJTransitAPIError("getStationList returned no stations")
        self._stations, self._stations_fetched = stations, now_local()
        return stations

    async def train_lines(self) -> tuple[RailLine, ...]:
        """Return all rail lines.

        RailData publishes its lines in an appendix, not as an endpoint, so
        this is a table. The codes are the codes of the website's alert feed.
        So the alert sensors match lines in the same way for both sources.
        """
        return LINES

    async def train_run(self, train: str) -> TrainRun:
        """Return where a train is on its route.

        :raise NJTransitNotFoundError: The train does not run today. For an
            unknown train and for a train that is not running, the endpoint
            gives an empty stop list. It does not tell the difference.
        """
        payload = await self._call("getTrainStopList", train=train)
        run = parse_train_run(train, payload if isinstance(payload, dict) else None)
        if not run.stops:
            raise NJTransitNotFoundError(f"getTrainStopList has no stops for {train}")
        return run

    async def scheduled_trips(
        self,
        origin: str,
        destination: str,
        on: date | None = None,
    ) -> tuple[ScheduledTrip, ...]:
        """Return all direct trains between two stations on one day.

        The client joins the schedules of the two stations by train number.
        This finds only direct trains (SPEC §2.9). NJ Transit publishes the
        schedule of a day at midnight of that day. So a request for tomorrow
        returns nothing. It does not use one of the five calls each day for
        an answer that the API does not have yet.

        :param on: Service date, defaulting to today.
        """
        service_date = on or now_local().date()
        if service_date != now_local().date():
            _LOGGER.debug("RailData has no schedule for %s yet", service_date)
            return ()

        origin_code = await self._code_for(origin)
        destination_code = await self._code_for(destination)
        origin_calls = await self._schedule(origin_code, service_date)
        destination_calls = await self._schedule(destination_code, service_date)
        return join_schedules(origin_calls, destination_calls)

    async def _schedule(
        self, code: str, service_date: date
    ) -> tuple[ScheduleCall, ...]:
        """Return the day of one station. Download it no more than one time."""
        key = f"{code}|{service_date.isoformat()}"
        async with self._schedule_lock:
            data = await self._stored()
            schedules = data.setdefault(_STORE_SCHEDULES, {})
            if not isinstance(schedules, dict):
                schedules = data[_STORE_SCHEDULES] = {}

            if key not in schedules:
                payload = await self._call(
                    "getStationSchedule", station=code, NJTOnly="true"
                )
                if not isinstance(payload, list):
                    raise NJTransitAPIError(
                        f"getStationSchedule returned {type(payload).__name__}, "
                        "expected a list"
                    )
                compacted = _compact_schedule(code, payload)
                if compacted:
                    schedules[key] = compacted
                    _prune_schedules(schedules, service_date)
                    await self._persist()
                return parse_schedule(code, compacted)

            return parse_schedule(code, schedules[key])


async def _read_json(response: aiohttp.ClientResponse, method: str) -> Any:
    """Read a response body, up to a size limit, and decode it as JSON."""
    stream = response.content
    chunks = bytearray()
    while True:
        remaining = MAX_RESPONSE_BYTES + 1 - len(chunks)
        chunk = await stream.read(remaining)
        if not chunk:
            break
        chunks.extend(chunk)
        if len(chunks) > MAX_RESPONSE_BYTES:
            raise NJTransitConnectionError(
                f"{method} response exceeded {MAX_RESPONSE_BYTES} bytes"
            )
    return json.loads(chunks)


def _error_message(payload: Any) -> str:
    """Return the ``errorMessage`` of a response in lowercase, or an empty string."""
    if isinstance(payload, dict):
        message = payload.get("errorMessage")
        if isinstance(message, str):
            return message.casefold()
    return ""


def _raise_for_error_message(method: str, payload: dict[str, Any]) -> None:
    """Raise the exception for an ``errorMessage``, if there is one."""
    message = _error_message(payload)
    if not message:
        return
    if "usage limit" in message:
        raise NJTransitQuotaError(f"{method}: {payload['errorMessage']}")
    raise NJTransitAPIError(f"{method}: {payload['errorMessage']}")


def _parse_iso(value: Any) -> datetime | None:
    """Parse a stored ISO timestamp. Accept all other values with no error."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


# The fields that `parse_schedule` reads. The day of a station is a few
# hundred rows. The store keeps only these fields, so it stays at a few tens
# of kilobytes.
_SCHEDULE_FIELDS = (
    "TRAIN_ID",
    "SCHED_DEP_DATE",
    "DWELL_TIME",
    "DESTINATION",
    "LINE",
    "STATION_POSITION",
    "STOP_CODE",
)


def _compact_schedule(
    code: str, payload: list[dict[str, Any]] | None
) -> list[dict[str, Any]]:
    """Keep only the useful data from a ``getStationSchedule`` response."""
    kept = []
    for block in payload or ():
        if not isinstance(block, dict):
            continue
        if str(block.get("STATION_2CHAR", "")).strip().upper() != code:
            continue
        items = [
            {field: item.get(field) for field in _SCHEDULE_FIELDS}
            for item in block.get("ITEMS") or ()
            if isinstance(item, dict)
        ]
        if items:
            kept.append({"STATION_2CHAR": code, "ITEMS": items})
    return kept


def _prune_schedules(schedules: dict[str, Any], today: date) -> None:
    """Remove the station-days that are too old for another request."""
    cutoff = today - SCHEDULE_RETENTION
    for key in list(schedules):
        _, _, stamp = key.partition("|")
        try:
            day = date.fromisoformat(stamp)
        except ValueError:
            del schedules[key]
            continue
        if day < cutoff:
            del schedules[key]
