"""Data coordinators for the NJ Transit integration.

A config entry is a *commute*: an origin and a destination. So two or more
entries can have the same origin, and all entries share the system status
feed. If each entry had its own coordinators, two commutes from the same
station would poll the same board two times. So the shared coordinators are
in ``hass.data``, and the code counts how many entries use each one. See
:class:`CoordinatorStore`.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api.exceptions import (
    NJTransitAuthError,
    NJTransitConnectionError,
    NJTransitError,
    NJTransitNotFoundError,
)
from .api.models import (
    DepartureBoard,
    RailLine,
    ScheduledTrip,
    Station,
    SystemAlert,
    TrainRun,
)
from .api.parsing import TZ, now_local
from .api.source import RailSource
from .const import DOMAIN, ROUTE_INTERVAL, SOURCE_WEBSITE, STATIC_INTERVAL

_LOGGER = logging.getLogger(__name__)


@dataclass
class StaticData:
    """Reference data that changes only about as often as the timetable."""

    stations: tuple[Station, ...] = ()
    lines: tuple[RailLine, ...] = ()


@dataclass
class RouteData:
    """The trains that go from the origin to the destination, and when.

    ``train_ids`` is the destination filter. The board shows only these
    trains, not only the rows whose label mentions the destination. This lets
    a trip with a change of train count as a usable train.
    """

    train_ids: frozenset[str] = frozenset()
    trips: tuple[ScheduledTrip, ...] = ()
    complete: bool = True
    """``False`` when the code could not get the trains. The caller must then
    use only the destination label on the board."""


class NJTransitCoordinator[T](DataUpdateCoordinator[T]):
    """Shared error handling for the coordinators of this integration.

    There are two types of coordinator. The difference is who owns them.

    A *per-entry* coordinator (route, progress) belongs to one commute. It is
    made in the usual Home Assistant way: it is attached to the entry that is
    in setup. So the unload of the entry stops it, and its authentication
    errors start the reauth of that entry.

    All commutes in a :class:`CoordinatorStore` use a *shared* coordinator
    (reference data, alerts, the board of a station). It must **not** be
    attached to the entry that made it. Home Assistant stops an attached
    coordinator when its entry unloads. So a shared board made during the
    setup of entry A stopped when A reloaded (for an options change or a
    reconfigure). Then the sensors of entry B were unavailable permanently,
    while entry B showed as loaded. For this reason, shared coordinators have
    no config entry. The code does by hand the two things that the
    attachment would have done: the store stops them when the last commute
    leaves, and the store sends an authentication error to all entries in it
    through ``auth_failed``.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        client: RailSource,
        name: str,
        interval: timedelta,
        *,
        shared: bool = False,
    ) -> None:
        """Initialize the coordinator.

        :param shared: Whether this coordinator continues to exist after any
            one config entry unloads. Shared coordinators are not attached to
            the entry that is in setup. The class docstring tells why this is
            important.
        """
        if shared:
            super().__init__(
                hass,
                _LOGGER,
                config_entry=None,
                name=f"{DOMAIN} {name}",
                update_interval=interval,
            )
        else:
            super().__init__(
                hass,
                _LOGGER,
                name=f"{DOMAIN} {name}",
                update_interval=interval,
            )
        self.client = client
        self.auth_failed: Callable[[], None] | None = None
        """Called when the source rejects the credentials. The store sets it
        on shared coordinators, which have no entry of their own to reauth."""

    async def async_first_refresh(self) -> None:
        """Update one time during setup. If the update fails, setup fails.

        This does the same as ``async_config_entry_first_refresh`` for a
        coordinator with no entry, because that method needs an attached
        entry. The logs are the same as for a normal update: the first
        failure is an error, and the failures after it are debug messages.
        """
        await self.async_refresh()
        if not self.last_update_success:
            raise ConfigEntryNotReady(str(self.last_exception))

    def _reject_credentials(self, err: NJTransitAuthError) -> UpdateFailed:
        """Return the exception to raise for a rejected credential.

        When :meth:`CoordinatorStore.adopt` has set ``auth_failed``, the
        reauth goes to the account entry that owns the store. The code does
        not raise ``ConfigEntryAuthFailed`` on a commute entry, which has no
        credentials.
        """
        if self.auth_failed is not None:
            self.auth_failed()
            return UpdateFailed(f"Credentials rejected: {err}")
        if self.config_entry is not None:
            raise ConfigEntryAuthFailed(str(err)) from err
        return UpdateFailed(f"Credentials rejected: {err}")


class SystemStatusCoordinator(NJTransitCoordinator[tuple[SystemAlert, ...]]):
    """Polls the service alert feed for the whole system.

    All config entries share it, because the feed is not for one station.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        client: RailSource,
        name: str,
        interval: timedelta,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(hass, client, name, interval, shared=True)

    async def _async_update_data(self) -> tuple[SystemAlert, ...]:
        try:
            return await self.client.system_status()
        except NJTransitAuthError as err:
            raise self._reject_credentials(err) from err
        except NJTransitConnectionError as err:
            raise UpdateFailed(f"Could not reach NJ Transit: {err}") from err
        except NJTransitError as err:
            # This is not a connection problem, so the endpoint probably
            # changed.
            _LOGGER.warning("System status request failed: %s", err)
            raise UpdateFailed(str(err)) from err


class DepartureCoordinator(NJTransitCoordinator[DepartureBoard]):
    """Polls the departure board of one station.

    Commutes that leave from the same station share it.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        client: RailSource,
        station: str,
        interval: timedelta,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(hass, client, f"departures {station}", interval, shared=True)
        self.station = station

    async def _async_update_data(self) -> DepartureBoard:
        try:
            return await self.client.departures(self.station)
        except NJTransitAuthError as err:
            raise self._reject_credentials(err) from err
        except NJTransitConnectionError as err:
            raise UpdateFailed(f"Could not reach NJ Transit: {err}") from err
        except NJTransitError as err:
            _LOGGER.warning("Departure board for %s failed: %s", self.station, err)
            raise UpdateFailed(str(err)) from err


class StaticCoordinator(NJTransitCoordinator[StaticData]):
    """Gets the reference data for stations and lines."""

    def __init__(self, hass: HomeAssistant, client: RailSource) -> None:
        """Initialize the coordinator."""
        super().__init__(hass, client, "reference data", STATIC_INTERVAL, shared=True)

    async def _async_update_data(self) -> StaticData:
        try:
            return StaticData(
                stations=await self.client.stations(),
                lines=await self.client.train_lines(),
            )
        except NJTransitAuthError as err:
            raise self._reject_credentials(err) from err
        except NJTransitConnectionError as err:
            raise UpdateFailed(f"Could not reach NJ Transit: {err}") from err
        except NJTransitError as err:
            _LOGGER.warning("Reference data request failed: %s", err)
            raise UpdateFailed(str(err)) from err


# The time when the route coordinator gets the day's trains again. The
# RailData documentation says that a time after 1:30 AM is better. This value
# adds a margin to that time.
ROUTE_REFRESH_AT = time(1, 45)


def until_next(at: time, now: datetime) -> timedelta:
    """Return the time until the next local time ``at``."""
    local = now.astimezone(TZ)
    target = local.replace(
        hour=at.hour, minute=at.minute, second=at.second, microsecond=0, fold=0
    )
    if target.astimezone(UTC) <= now.astimezone(UTC):
        target += timedelta(days=1)
    return target.astimezone(UTC) - now.astimezone(UTC)


class RouteCoordinator(NJTransitCoordinator[RouteData]):
    """Finds the trains for a commute, one time each day.

    This is timetable data only, so one update each day is enough. The code
    queries each date, so weekend and holiday timetables are correct with no
    special code.

    If this fails, the integration continues to work with less data. The
    coordinator returns ``complete=False``, and entities use only the
    destination label on the board. It is much better to lose the better
    filter than to lose all departures.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        client: RailSource,
        origin: str,
        destination: str,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass, client, f"route {origin} to {destination}", ROUTE_INTERVAL
        )
        self.origin = origin
        self.destination = destination

    async def _async_update_data(self) -> RouteData:
        # Each update sets the next one at the same time early in the
        # morning, not one day after setup. The RailData source publishes
        # the schedule of a day at midnight of that day, and nothing about
        # tomorrow before then. So with an update at 15:00, a commute would
        # show yesterday's trains until 15:00 the next day. For the website
        # the time has no effect, because the code asks it for today and
        # tomorrow in both cases. So both sources use the same schedule.
        now = now_local()
        self.update_interval = until_next(ROUTE_REFRESH_AT, now)
        today = now.date()
        tomorrow = today + timedelta(days=1)

        trips: list[ScheduledTrip] = []
        complete = True
        for service_date in (today, tomorrow):
            try:
                trips.extend(await self._trips_for(service_date))
            except NJTransitAuthError as err:
                if self.auth_failed is not None:
                    self.auth_failed()
                raise UpdateFailed(f"Credentials rejected: {err}") from err
            except NJTransitError as err:
                _LOGGER.warning(
                    "Could not resolve %s -> %s for %s: %s",
                    self.origin,
                    self.destination,
                    service_date,
                    err,
                )
                complete = False

        if not trips:
            # Keep the trains from the last update. Do not clear the filter,
            # because then all entities would show the whole board.
            if self.data is not None:
                return RouteData(
                    train_ids=self.data.train_ids,
                    trips=self.data.trips,
                    complete=False,
                )
            return RouteData(complete=False)

        # Direct trains only. A trip with a change of train is a real way to
        # travel. But to show it, the board would show a row with a
        # different destination: train 880 shows "Hoboken" on a Penn Station
        # board. Nothing tells you where to change, or that you must change.
        # A rider who wants the connection can find it. No rider wants to
        # find it by getting on the wrong train. Short Hills to New York Penn
        # has about 23 direct trains a day, and 18 more that need a change.
        usable = [trip for trip in trips if not trip.has_transfer]

        # The exception is a route with no direct train. Gladstone to New
        # York Penn has no direct train at all. An empty board there would
        # look like "no trains" and not "no direct trains". That is worse
        # than showing the trips with a change.
        if not usable:
            _LOGGER.info(
                "No direct service %s -> %s; falling back to transfer itineraries",
                self.origin,
                self.destination,
            )
            usable = trips

        return RouteData(
            train_ids=frozenset(trip.train_id for trip in usable),
            trips=tuple(sorted(usable, key=lambda trip: trip.departure)),
            complete=complete,
        )

    async def _trips_for(self, service_date: date) -> tuple[ScheduledTrip, ...]:
        """Return the trips of one service day. Return none if there is no service."""
        try:
            return await self.client.scheduled_trips(
                self.origin, self.destination, on=service_date
            )
        except NJTransitNotFoundError:
            # This error is the same as for a station name that the endpoint
            # does not know: both give the same general error. The config
            # flow checks the names first, so here the code reads it as no
            # service.
            _LOGGER.debug(
                "No service %s -> %s on %s",
                self.origin,
                self.destination,
                service_date,
            )
            return ()


@dataclass
class CoordinatorStore:
    """Coordinators that config entries share, with a count of their users.

    Two commutes from Short Hills must share one board poll. If one of them
    unloads, the board must stay for the other. There are tests for both
    directions. If one is wrong, there is a leak. If the other is wrong, the
    entry that stays stops working.
    """

    client: RailSource
    """The one client that all coordinators in this store poll through.

    It is shared, so that entries on the same RailData account share a token
    and the schedules that it downloaded. RailData limits both of these each
    day."""

    static: StaticCoordinator
    status: SystemStatusCoordinator
    account_entry_id: str | None = None
    """The RailData account entry that owns this store, if there is one.

    ``None`` for the website store, which has no credentials to reauth. The
    coordinators of a RailData store report a rejected credential only to
    this entry (SPEC §8.1). They do not report it to each commute that uses
    the store. That would start one reauth flow for each commute, for one
    wrong password."""
    boards: dict[str, DepartureCoordinator] = field(default_factory=dict)
    _board_users: dict[str, set[str]] = field(default_factory=dict)
    _users: set[str] = field(default_factory=set)
    """The IDs of the entries that use this store."""
    _board_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def claim(self, entry_id: str) -> None:
        """Record that an entry uses the shared coordinators."""
        self._users.add(entry_id)

    @property
    def users(self) -> frozenset[str]:
        """Return the IDs of the entries that use this store now."""
        return frozenset(self._users)

    def adopt(
        self, hass: HomeAssistant, coordinator: NJTransitCoordinator[Any]
    ) -> None:
        """Give a shared coordinator the entry functions that it does not have.

        A shared coordinator has no entry. Without this, a rejected
        credential would only be a log message. This sends it to the account
        entry, which does the reauth. It does not send it to each commute
        that uses the store. Those commutes use the same credentials, but
        they do not hold them.
        """

        @callback
        def start_reauth() -> None:
            entry_id = self.account_entry_id
            if entry_id is None:
                return
            entry = hass.config_entries.async_get_entry(entry_id)
            if entry is not None:
                entry.async_start_reauth(hass)

        coordinator.auth_failed = start_reauth

    def release(self, entry_id: str) -> bool:
        """Remove an entry from the users of the store.

        :return: ``True`` when no entries are left, so the caller can remove
            the store.
        """
        self._users.discard(entry_id)
        return not self._users

    async def board_for(
        self,
        hass: HomeAssistant,
        client: RailSource,
        station: str,
        interval: timedelta,
        entry_id: str,
    ) -> DepartureCoordinator:
        """Return the board coordinator for a station. Make it if necessary."""
        async with self._board_lock:
            coordinator = self.boards.get(station)
            if coordinator is None:
                coordinator = DepartureCoordinator(hass, client, station, interval)
                self.adopt(hass, coordinator)
                try:
                    await coordinator.async_first_refresh()
                except BaseException:
                    await coordinator.async_shutdown()
                    raise
                self.boards[station] = coordinator

            self._board_users.setdefault(station, set()).add(entry_id)
            return coordinator

    async def release_board(self, station: str, entry_id: str) -> None:
        """Remove an entry from the users of the board of a station.

        The code removes the coordinator only when no entry uses it. This
        function exists to prevent one bug: stopping the coordinator while
        a different commute still polls that station.
        """
        async with self._board_lock:
            users = self._board_users.get(station)
            if users is None:
                return

            users.discard(entry_id)
            if users:
                return

            self._board_users.pop(station, None)
            coordinator = self.boards.pop(station, None)
            if coordinator is not None:
                await coordinator.async_shutdown()

    async def async_shutdown(self) -> None:
        """Stop all coordinators that this store owns, including the boards.

        For the website store, this runs when the last commute releases it.
        For a RailData store, it runs only when the account entry unloads
        (`_async_unload_account_entry` in ``__init__``). The credentials
        belong to the account, not to a commute. So a commute alone must
        never keep this store running, or keep a client that a reauth will
        replace."""
        for coordinator in list(self.boards.values()):
            await coordinator.async_shutdown()
        self.boards.clear()
        self._board_users.clear()
        await self.static.async_shutdown()
        await self.status.async_shutdown()


def store_for(
    hass: HomeAssistant, key: str = SOURCE_WEBSITE
) -> CoordinatorStore | None:
    """Return the shared store for one data source, if it exists.

    There is a store for each source, not one for the domain, because the
    two sources are different feeds. A board from the website and a board
    from RailData are not the same board, and the RailData client belongs to
    one account. ``key`` is the source name. For RailData, the account is
    added at the end. See :func:`~.store_key`.
    """
    stores = hass.data.get(DOMAIN)
    if not isinstance(stores, dict):
        return None
    store = stores.get(key)
    return store if isinstance(store, CoordinatorStore) else None


def register_store(hass: HomeAssistant, key: str, store: CoordinatorStore) -> None:
    """Make ``store`` the shared store for a data source."""
    hass.data.setdefault(DOMAIN, {})[key] = store


def forget_store(hass: HomeAssistant, key: str) -> None:
    """Remove the store of a data source when nothing uses it."""
    stores = hass.data.get(DOMAIN)
    if isinstance(stores, dict):
        stores.pop(key, None)
        if not stores:
            hass.data.pop(DOMAIN, None)


class ProgressCoordinator(NJTransitCoordinator[TrainRun | None]):
    """Follows one train along its route.

    The stop list costs one request for each train, and the code cannot get
    it from the board request (SPEC §2.2). That is why tracking for each
    train was not in the first version. When the code follows only the
    favorite train, it costs one request for each poll, not nineteen.

    The caller gives the function that selects the train. This class does not
    select it, because the selection needs the destination filter, which is
    in the entity layer. If a coordinator imported it, the imports would be
    circular. The function gets the trip that the coordinator follows now,
    so it can decide to continue with it. This is important after the train
    leaves: the board removes a train that has left. If the function
    selected again from the start, it would follow the *next* favorite train
    while you are on the last one.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        client: RailSource,
        pick: Callable[[TrainRun | None], str | None],
        interval: timedelta,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(hass, client, "train progress", interval)
        self._pick = pick

    async def _async_update_data(self) -> TrainRun | None:
        # Here, `self.data` is still the last trip. The coordinator replaces
        # it only after this function returns.
        train_id = self._pick(self.data)
        if train_id is None:
            # There is no favorite train to follow now. The early return is
            # important: without it, the code would make a request each
            # minute, all day, for a train that nobody waits for.
            return None

        try:
            return await self.client.train_run(train_id)
        except NJTransitNotFoundError:
            # A favorite train that does not run today. This is normal on a
            # weekend or after a timetable change. The update must not fail
            # for this reason.
            _LOGGER.debug("Train %s is not in service", train_id)
            return None
        except NJTransitAuthError as err:
            if self.auth_failed is not None:
                self.auth_failed()
            raise UpdateFailed(f"Credentials rejected: {err}") from err
        except NJTransitConnectionError as err:
            raise UpdateFailed(f"Could not reach NJ Transit: {err}") from err
        except NJTransitError as err:
            _LOGGER.warning("Train progress for %s failed: %s", train_id, err)
            raise UpdateFailed(str(err)) from err


@dataclass
class EntryRuntime:
    """All the data that one config entry needs while it runs."""

    client: RailSource
    static: StaticCoordinator
    status: SystemStatusCoordinator
    board: DepartureCoordinator
    route: RouteCoordinator
    progress: ProgressCoordinator
    origin: str
    destination: str | None
    store_key: str
    """The shared store that this entry used at setup.

    The entry keeps this value. It does not calculate it again at unload,
    because a reconfigure changes the entry's data *before* it reloads the
    entry. A key from the new data would find the wrong store and release
    nothing. The coordinators of the old store would then continue to poll,
    with no entry to stop them."""

    origin_coordinates: tuple[float, float] | None = None
    """The location of the origin station, if the endpoint gave it.

    The code gets it one time at setup and never updates it. Stations do not
    move, so a request at each poll to check this is not useful. ``None``
    when the request failed, or when the title is an extra name for one
    level of a station, which the location operation does not know
    (SPEC §3.9)."""

    options: dict[str, Any] = field(default_factory=dict)
    """The options that this entry was made with.

    The update listener compares them with the new options. If no option
    that needs a reload changed, it does not reload."""


@dataclass
class AccountRuntime:
    """The data that a RailData account entry needs while it runs.

    This has much less data than :class:`EntryRuntime`, on purpose. An
    account entry has no board, route or destination. It owns the client and
    the store made from it. All commute entries that refer to it share
    them."""

    client: RailSource
    store_key: str
    """The shared store that has the coordinators of this account.

    The entry keeps this value, and does not calculate it again at unload,
    for the same reason as a commute: unload must release the store that the
    entry used, not a store from data that may have changed."""


type NJTransitConfigEntry = ConfigEntry[EntryRuntime]
type NJTransitAccountConfigEntry = ConfigEntry[AccountRuntime]
