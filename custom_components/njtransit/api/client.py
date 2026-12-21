"""Transport for NJ Transit's private GraphQL endpoint."""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, time, timedelta
from typing import Any

import aiohttp

from .exceptions import (
    NJTransitAPIError,
    NJTransitConnectionError,
    NJTransitError,
    NJTransitNotFoundError,
    NJTransitRequestError,
)
from .models import (
    DepartureBoard,
    NearbyStation,
    RailLine,
    ScheduledTrip,
    Station,
    SystemAlert,
    TrainRun,
)
from .parsing import (
    TZ,
    now_local,
    parse_alerts,
    parse_board,
    parse_lines,
    parse_nearby_stations,
    parse_station_coordinates,
    parse_stations,
    parse_stops,
    parse_trips,
)
from .queries import (
    DEPARTURE_BOARD,
    ENDPOINT,
    NEAREST_STATIONS,
    PLANNER_DATE_FORMAT,
    PLANNER_TIME_FORMAT,
    STATION_COORDINATES,
    STATIONS,
    STOP_LIST,
    SYSTEM_STATUS,
    TRAIN_LINES,
    TRIP_PLANNER,
    TRIP_PLANNER_DEFAULTS,
    Operation,
)

_LOGGER = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 30.0
MAX_RESPONSE_BYTES = 10 * 1024 * 1024

# The planner gives exactly three trips for each call, so a service day needs
# about 24 calls. This limit stops a loop that never moves forward. It is not
# the number of calls needed for a full day: 24 calls covered 4:49 AM to
# 11:38 PM for Short Hills to New York Penn. See SPEC §2.6.
_PAGE_START = time(4, 0)
_MAX_PAGES = 40

# When a page gives no trip later than its start time, move forward by this
# much. Without this, the loop would request the same page again and again.
_PAGE_NUDGE = timedelta(minutes=30)


async def _read_json(response: aiohttp.ClientResponse, label: str) -> Any:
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
                f"{label} response exceeded {MAX_RESPONSE_BYTES} bytes"
            )
    return json.loads(chunks)


class NJTransitClient:
    """Talks to NJ Transit's GraphQL endpoint.

    Each call is a named operation, with its arguments in ``variables``. The
    WAF in front of the endpoint always rejects arguments written in the
    query text. So this is a requirement, not a choice of style.
    """

    def __init__(
        self,
        session: aiohttp.ClientSession,
        *,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        """Initialize the client.

        :param session: The session to use. The caller gives it, and this
            module does not make it, so this module does not depend on the
            lifecycle of a framework.
        :param timeout: The timeout for each request, in seconds.
        """
        self._session = session
        self._timeout = aiohttp.ClientTimeout(total=timeout)

    async def _execute(
        self,
        operation: Operation,
        variables: dict[str, Any] | None = None,
    ) -> Any:
        """Run an operation, and return the data of its root field.

        :raise NJTransitConnectionError: The client could not connect.
        :raise NJTransitRequestError: The WAF rejected the request.
        :raise NJTransitAPIError: GraphQL returned errors.
        :raise NJTransitNotFoundError: The payload was null.
        """
        body = {
            "operationName": operation.name,
            "variables": variables or {},
            "query": operation.document,
        }

        try:
            async with self._session.post(
                ENDPOINT,
                json=body,
                headers={"content-type": "application/json"},
                timeout=self._timeout,
            ) as response:
                # Errors come back as JSON with a status that is not 200. So
                # read the body first. `raise_for_status()` here would discard
                # the only useful error data.
                payload = await _read_json(response, operation.name)
        except aiohttp.ClientError as err:
            raise NJTransitConnectionError(
                f"{operation.name} could not reach the endpoint: {err}"
            ) from err
        except TimeoutError as err:
            raise NJTransitConnectionError(f"{operation.name} timed out") from err
        except ValueError as err:
            raise NJTransitConnectionError(
                f"{operation.name} returned a non-JSON response"
            ) from err

        if not isinstance(payload, dict):
            raise NJTransitConnectionError(
                f"{operation.name} returned {type(payload).__name__}, expected an object"
            )

        # The WAF answers before GraphQL gets the request, in its own
        # format.
        if "message" in payload and "data" not in payload:
            raise NJTransitRequestError(
                f"{operation.name} was rejected: {payload.get('message')}"
            )

        data = payload.get("data")
        if not isinstance(data, dict):
            raise NJTransitAPIError(f"{operation.name} returned no data")

        # Errors are under `data` for application errors, and at the top
        # level for validation errors.
        errors = data.get("errors") or payload.get("errors")
        if errors:
            if isinstance(errors, list) and isinstance(errors[0], dict):
                message = errors[0].get("message", "unknown error")
            else:
                message = str(errors)
            raise NJTransitAPIError(f"{operation.name}: {message}")

        result = data.get(operation.root_field)
        if result is None:
            raise NJTransitNotFoundError(
                f"{operation.name} returned no {operation.root_field}"
            )
        return result

    async def system_status(self) -> tuple[SystemAlert, ...]:
        """Return all service alerts now, for all lines and modes."""
        return parse_alerts(await self._execute(SYSTEM_STATUS))

    async def departures(self, station: str) -> DepartureBoard:
        """Return the departure board of a station.

        :param station: A station title from :meth:`stations`. The endpoint
            accepts names that are almost correct, but an unknown name raises
            an error.
        :raise NJTransitNotFoundError: The endpoint did not know the station.
        """
        payload = await self._execute(DEPARTURE_BOARD, {"station": station})
        return parse_board(station, payload, now_local())

    async def stations(self) -> tuple[Station, ...]:
        """Return the official station list.

        Some stations are in the list with more than one title. So remove
        duplicates by :attr:`~.Station.penta_id` before you show the list to a
        user.
        """
        return parse_stations(await self._execute(STATIONS))

    async def nearest_stations(
        self, latitude: float, longitude: float
    ) -> tuple[NearbyStation, ...]:
        """Return the rail stations near a location, nearest first.

        The integration uses this to suggest the station that a user leaves
        from. The API gives distances in feet. This function changes them to
        meters, because all other code in the integration that measures
        distance uses metric units. If one codebase uses both units, a radius
        can become 3.28 times too large.
        """
        payload = await self._execute(
            NEAREST_STATIONS, {"_latLong": f"{latitude},{longitude}"}
        )
        return parse_nearby_stations(payload)

    async def station_coordinates(self, title: str) -> tuple[float, float] | None:
        """Return a station's ``(latitude, longitude)``, or ``None``.

        ``None`` means that the endpoint did not know the title. This occurs
        for the extra names of station levels in SPEC §3.5. The function does
        not guess, on purpose. For a title that it does not know, this
        operation returns real stations several miles away. If the function
        used the nearest one, it would put a station in the wrong town, and
        not say that it did not know. See SPEC §3.9.
        """
        payload = await self._execute(
            STATION_COORDINATES, {"title": title, "_latLong": None}
        )
        return parse_station_coordinates(payload, title)

    async def train_lines(self) -> tuple[RailLine, ...]:
        """Return all rail lines."""
        return parse_lines(await self._execute(TRAIN_LINES))

    async def train_run(self, train: str) -> TrainRun:
        """Return where a train is on its route.

        This is the only feed that tells where a train *is*, not when it is
        due. It costs one request for each train, and the code cannot get it
        from the board request (SPEC §2.2). So callers must ask only about
        the trains that they need.

        :raise NJTransitNotFoundError: The train does not run today. The
            endpoint returns null data for an ID that it does not know and
            for a train that is not running, and it does not tell the
            difference.
        """
        payload = await self._execute(STOP_LIST, {"train": train})
        return TrainRun(train_id=train, stops=parse_stops(payload, now_local()))

    async def _planner_page(
        self,
        origin: str,
        destination: str,
        when: datetime,
    ) -> tuple[ScheduledTrip, ...]:
        """Return the three trips that leave at ``when`` or later."""
        variables = {
            **TRIP_PLANNER_DEFAULTS,
            "origin": origin,
            "destination": destination,
            "date": when.strftime(PLANNER_DATE_FORMAT),
            "time": when.strftime(PLANNER_TIME_FORMAT),
        }
        return parse_trips(await self._execute(TRIP_PLANNER, variables), when)

    async def scheduled_trips(
        self,
        origin: str,
        destination: str,
        on: date | None = None,
    ) -> tuple[ScheduledTrip, ...]:
        """Return all scheduled trips between two stations on one day.

        The planner gives exactly three trips for each call, also when much
        of the day is left. So this function requests page after page. It
        moves the start time past the latest departure of each page, until
        the whole day is done. One call would give four trains for a pair of
        stations that really has fifty-one in a service day.

        This is timetable data only. The planner gives no live data. See
        SPEC §2.4.

        :param origin: Origin station title.
        :param destination: Destination station title.
        :param on: Service date, defaulting to today.
        :raise NJTransitNotFoundError: There are no trips. Note that an
            unknown station name gives the same error.
        """
        service_date = on or now_local().date()
        cursor = datetime.combine(service_date, _PAGE_START, tzinfo=TZ)
        end_of_day = cursor.replace(hour=23, minute=59)

        found: dict[str, ScheduledTrip] = {}
        pages = 0

        while cursor <= end_of_day and pages < _MAX_PAGES:
            try:
                trips = await self._planner_page(origin, destination, cursor)
            except NJTransitNotFoundError:
                # The loop usually stops when it gets past the end of the
                # service day. This is not a failure, but only if the loop
                # found some trips.
                if found:
                    break
                raise
            except NJTransitError:
                # A failure in the middle gives only part of the day. Keep it,
                # for the same reason as the page limit: the set of trains is
                # a filter, and a filter that is not complete is better than
                # no filter. Raise an error only when there is nothing to
                # keep.
                if not found:
                    raise
                _LOGGER.warning(
                    "Paging %s -> %s failed after %d requests; "
                    "schedule for %s is incomplete",
                    origin,
                    destination,
                    pages,
                    service_date,
                )
                break
            pages += 1

            if not trips:
                break

            for trip in trips:
                found.setdefault(trip.train_id, trip)

            latest = max(trip.departure for trip in trips)
            nudged = latest + timedelta(minutes=1)
            # If all trips on a page leave at the same time, the loop would
            # request the same page again and again. This prevents that.
            cursor = nudged if nudged > cursor else cursor + _PAGE_NUDGE

        if pages >= _MAX_PAGES:
            _LOGGER.warning(
                "Stopped paging %s -> %s at %d requests; schedule may be incomplete",
                origin,
                destination,
                _MAX_PAGES,
            )

        return tuple(sorted(found.values(), key=lambda trip: trip.departure))
