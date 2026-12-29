"""NJ Transit rail departures and service alerts for Home Assistant."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any, Final

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store

from .account import async_create_account_entry, find_account_entry, is_account_entry
from .api.client import NJTransitClient
from .api.exceptions import (
    NJTransitAuthError,
    NJTransitError,
)
from .api.models import TrainRun
from .api.parsing import now_local
from .api.raildata import RailDataClient
from .api.source import RailSource
from .const import (
    CONF_ACCOUNT,
    CONF_DEPARTURE_INTERVAL,
    CONF_DESTINATION,
    CONF_DESTINATION_ID,
    CONF_FAVORITE_TRAINS,
    CONF_LOOKAHEAD,
    CONF_ORIGIN,
    CONF_ORIGIN_ID,
    CONF_STATUS_INTERVAL,
    CONFIG_ENTRY_VERSION,
    DEFAULT_DEPARTURE_INTERVAL,
    DEFAULT_LOOKAHEAD,
    DEFAULT_STATUS_INTERVAL,
    DOMAIN,
    MIN_INTERVAL,
    SOURCE_RAILDATA,
    SOURCE_WEBSITE,
)
from .coordinator import (
    AccountRuntime,
    CoordinatorStore,
    EntryRuntime,
    NJTransitAccountConfigEntry,
    NJTransitConfigEntry,
    ProgressCoordinator,
    RouteCoordinator,
    StaticCoordinator,
    SystemStatusCoordinator,
    forget_store,
    register_store,
    store_for,
)
from .entity import normalize_train_ids, usable_departures
from .frontend import async_register_card, unregister_card
from .sources import (
    account_entry_for,
    build_client,
    source_of,
    store_key,
    website_client,
)

# Prevents two entries that set up at the same time from both making the
# shared store.
_SETUP_LOCK: Final = f"{DOMAIN}_setup_lock"

# Prevents two commute entries with the same username from each making a
# RailData account entry when they migrate during the same startup. See
# `async_migrate_entry`.
_MIGRATION_LOCK: Final = f"{DOMAIN}_migration_lock"

# From August to November 2026, this code recorded the track history. The
# goal was to test if the board's history could predict a track, or if a late
# track could warn of a bad commute. Neither was true (SPEC §7.2), so we
# removed the recorder. Its file is the largest file that the integration
# ever wrote. Without this code, it would stay in `.storage` permanently. The
# code deletes it one time at each start. You can remove this code after a
# few releases, when all installations have upgraded.
_RETIRED_HISTORY_KEY: Final = f"{DOMAIN}.track_history"
_RETIRED_HISTORY_CLEARED: Final = f"{DOMAIN}_retired_history_cleared"

# The maximum time that the code continues to follow one train, from when it
# started to follow it.
#
# This is only a safety limit for a feed that stops updating. On a normal
# trip, the code stops following the train when the train goes past the
# destination. For a real commute, that is much sooner than this limit. The
# limit is *not* measured from the scheduled arrival, on purpose. Stop-list
# times are clock times as text, and they move to tomorrow after they pass
# (SPEC §3.6). So the arrival time of an old trip always moves later, and a
# limit from it would never stop the code.
FOLLOW_LIMIT: Final = timedelta(hours=2)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.CALENDAR,
    Platform.EVENT,
    Platform.SENSOR,
]


def _interval(entry: NJTransitConfigEntry, key: str, default: int) -> timedelta:
    """Return a poll interval from the options, not less than NJ Transit's minimum."""
    seconds = entry.options.get(key, default)
    return timedelta(seconds=max(MIN_INTERVAL, int(seconds)))


async def _async_remove_retired_history(hass: HomeAssistant) -> None:
    """Delete the file of the old track history, one time at each start.

    The flag is set before the `await`, so entries that set up at the same
    time do not each schedule the deletion. After the first start, the file
    is usually missing. That is not an error: `Store.async_remove` ignores
    it.
    """
    if hass.data.get(_RETIRED_HISTORY_CLEARED):
        return
    hass.data[_RETIRED_HISTORY_CLEARED] = True
    await Store[dict[str, Any]](hass, 1, _RETIRED_HISTORY_KEY).async_remove()


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a config entry: a commute or a RailData account."""
    await _async_remove_retired_history(hass)
    if is_account_entry(entry):
        return await _async_setup_account_entry(hass, entry)
    return await _async_setup_commute_entry(hass, entry)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry: a commute or a RailData account."""
    if is_account_entry(entry):
        return await _async_unload_account_entry(hass, entry)
    return await _async_unload_commute_entry(hass, entry)


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Move the credentials of an old RailData commute to an account entry.

    Before the RailData account entry existed, each RailData commute entry
    held its own username and password. Two commutes on one account each held
    the *same* password, and each checked it and did reauth separately,
    although they always shared one client (SPEC §7.1). This function moves
    all such entries to one account entry for each username. If a different
    commute with the same username has already migrated, it uses that
    account entry. If not, it makes a new one.

    Website entries have no credentials. This function changes only their
    version.
    """
    if entry.version > CONFIG_ENTRY_VERSION:
        # The version is newer than this code knows. Stop, and do not guess
        # what changed.
        return False

    if entry.version < CONFIG_ENTRY_VERSION:
        new_data = dict(entry.data)
        if source_of(entry) == SOURCE_RAILDATA and CONF_USERNAME in new_data:
            username = str(new_data.pop(CONF_USERNAME))
            password = str(new_data.pop(CONF_PASSWORD, ""))
            account = await _async_ensure_account_entry(hass, username, password)
            new_data[CONF_ACCOUNT] = account.entry_id
        hass.config_entries.async_update_entry(
            entry, data=new_data, version=CONFIG_ENTRY_VERSION
        )

    return True


async def _async_ensure_account_entry(
    hass: HomeAssistant, username: str, password: str
) -> ConfigEntry:
    """Return the account entry for ``username``. Make it if necessary.

    This function uses a lock. So when two commute entries with the same
    username migrate during the same startup, they make exactly one account
    entry.
    """
    lock: asyncio.Lock = hass.data.setdefault(_MIGRATION_LOCK, asyncio.Lock())
    async with lock:
        existing = find_account_entry(hass, username)
        if existing is not None:
            return existing
        return await async_create_account_entry(hass, username, password)


# -- the RailData account --------------------------------------------------


async def _async_setup_account_entry(
    hass: HomeAssistant, entry: NJTransitAccountConfigEntry
) -> bool:
    """Set up a RailData account: one client, one token and one set of
    downloaded schedules. All commute entries that refer to it share them.

    This makes no entities. A commute entry needs this entry to be loaded
    (see `_async_setup_commute_entry`), and reloads when this entry loads.
    """
    key = f"{SOURCE_RAILDATA}:{entry.data.get(CONF_USERNAME, '')}"

    async with hass.data.setdefault(_SETUP_LOCK, asyncio.Lock()):
        store = store_for(hass, key)
        if store is None:
            client = build_client(hass, entry)
            assert isinstance(client, RailDataClient)
            try:
                # Not `fresh=True`. The config flow (or the migration that
                # made this entry) already checked this password. To check it
                # again at each restart would use the ten sign-ins each day
                # for no reason. This uses the token that is already in the
                # account's storage.
                await client.authenticate()
            except NJTransitAuthError as err:
                raise ConfigEntryAuthFailed(str(err)) from err
            except NJTransitError as err:
                raise ConfigEntryNotReady(str(err)) from err

            static = StaticCoordinator(hass, client)
            status = SystemStatusCoordinator(
                hass,
                client,
                "system status",
                timedelta(seconds=DEFAULT_STATUS_INTERVAL),
            )
            try:
                await static.async_first_refresh()
                await status.async_first_refresh()
            except BaseException:
                await status.async_shutdown()
                await static.async_shutdown()
                raise
            store = CoordinatorStore(
                client=client,
                static=static,
                status=status,
                account_entry_id=entry.entry_id,
            )
            store.adopt(hass, static)
            store.adopt(hass, status)
            register_store(hass, key, store)

        store.claim(entry.entry_id)

    entry.runtime_data = AccountRuntime(client=store.client, store_key=key)
    return True


async def _async_unload_account_entry(
    hass: HomeAssistant, entry: NJTransitAccountConfigEntry
) -> bool:
    """Unload a RailData account.

    The store always stops, also if a commute still uses it. The account is
    the only owner of the store. The list of users is only a record, and it
    cannot prevent the stop. When a reauth replaces the credentials of this
    account, the old client, with the wrong credentials, must never continue
    to run under the commutes that still use it. After the stop, all commutes
    that use the store reload. If this was a reauth, they get a new client
    with the correct credentials. If the user removed the account, they get
    `ConfigEntryNotReady`: a clear error that Home Assistant tries again.
    They do not continue to poll a client that no longer exists.
    """
    key = entry.runtime_data.store_key
    store = store_for(hass, key)
    if store is None:
        return True

    dependents = [entry_id for entry_id in store.users if entry_id != entry.entry_id]
    store.release(entry.entry_id)

    await store.async_shutdown()
    forget_store(hass, key)

    if hass.is_stopping:
        # At shutdown, all commutes unload together with this account. A
        # reload here would start a task that runs at the same time as the
        # shutdown. It would give "Task exception was never retrieved" or
        # `OperationNotAllowed` at each restart, for work that the shutdown
        # would immediately stop.
        return True

    for dependent_id in dependents:
        hass.config_entries.async_schedule_reload(dependent_id)

    return True


# -- a commute --------------------------------------------------------------


async def _async_setup_commute_entry(
    hass: HomeAssistant, entry: NJTransitConfigEntry
) -> bool:
    """Set up a commute from a config entry."""
    await async_register_card(hass)

    session = async_get_clientsession(hass)

    origin: str = entry.data[CONF_ORIGIN]
    destination: str | None = entry.data.get(CONF_DESTINATION)

    client: RailSource
    if source_of(entry) == SOURCE_RAILDATA:
        client, store = await _client_for_raildata_commute(
            hass, entry, origin, destination
        )
    else:
        client, store = await _client_for_website_commute(hass, entry)

    key = store_key(hass, entry)
    board = None
    route = None
    progress = None
    try:
        board = await store.board_for(
            hass,
            client,
            origin,
            _interval(entry, CONF_DEPARTURE_INTERVAL, DEFAULT_DEPARTURE_INTERVAL),
            entry.entry_id,
        )

        route = RouteCoordinator(hass, client, origin, destination or origin)
        store.adopt(hass, route)
        if destination:
            # If the code cannot get the trains, it uses label matching and
            # setup does not fail. So this does not use
            # async_config_entry_first_refresh, on purpose.
            await route.async_refresh()

        # When the code started to follow the current train. The safety limit
        # below uses it to limit how long the code follows one train, without
        # times from the feed.
        latched: dict[str, Any] = {"train": None, "since": None}

        def keep_following(run: TrainRun) -> bool:
            """Return whether to continue to follow the current train.

            True only after the train has gone past the origin and before it
            gets to the destination. In this period the board cannot help,
            because it removes a train that has left.

            The code also follows a train that you saw leave and did not get
            on. This code cannot tell the difference, because Home Assistant
            cannot see which platform you are on. The Dismiss button of the
            Live Activity solves this, and it already existed.
            """
            if destination is None:
                return False
            if run.stops_until(origin) is not None:
                return False
            if run.stops_until(destination) is None:
                return False

            now = now_local()
            if latched["train"] != run.train_id:
                latched["train"] = run.train_id
                latched["since"] = now
            return now - latched["since"] <= FOLLOW_LIMIT

        def pick_favorite(following: TrainRun | None) -> str | None:
            """Return the favorite train to follow now, if there is one.

            Only trains in the lookahead period count. Without this, the code
            would make a request each minute, all day, for a train that nobody
            waits for. This is here and not in the coordinator, because the
            selection needs the destination filter, which is in the entity
            layer.
            """
            if following is not None and keep_following(following):
                return following.train_id

            favorites = normalize_train_ids(entry.options.get(CONF_FAVORITE_TRAINS))
            if not favorites:
                return None

            horizon = now_local() + timedelta(
                minutes=int(entry.options.get(CONF_LOOKAHEAD, DEFAULT_LOOKAHEAD))
            )
            for departure in usable_departures(board.data, route.data, destination):
                if departure.scheduled > horizon:
                    break
                if departure.train_id.upper() in favorites:
                    return departure.train_id
            return None

        # The location of the origin, so an automation can find if you are
        # near enough to catch a train from it. The code gets it one time at
        # setup, because stations do not move. If this fails, setup does not
        # fail. The location is an extra feature on a commute that works.
        # Without a coordinate, an automation does not filter by location,
        # which is how it worked before this lookup existed.
        #
        # This always uses the website, for both sources. RailData publishes
        # no coordinates. This is one anonymous request for public data, not a
        # second feed to keep up to date (SPEC §2.9).
        try:
            origin_coordinates = await NJTransitClient(session).station_coordinates(
                origin
            )
        except NJTransitError:
            origin_coordinates = None

        progress = ProgressCoordinator(
            hass,
            client,
            pick_favorite,
            _interval(entry, CONF_DEPARTURE_INTERVAL, DEFAULT_DEPARTURE_INTERVAL),
        )
        store.adopt(hass, progress)
        # Not a first_refresh. A train that does not run today is normal, and
        # setup must not fail because of it.
        await progress.async_refresh()

        entry.runtime_data = EntryRuntime(
            client=client,
            static=store.static,
            status=store.status,
            board=board,
            route=route,
            progress=progress,
            origin=origin,
            destination=destination,
            store_key=key,
            origin_coordinates=origin_coordinates,
            options=dict(entry.options),
        )

        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        if progress is not None:
            await progress.async_shutdown()
        if route is not None:
            await route.async_shutdown()
        if board is not None:
            await store.release_board(origin, entry.entry_id)
        if store.release(entry.entry_id) and store.account_entry_id is None:
            await store.async_shutdown()
            forget_store(hass, key)
        raise

    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    return True


async def _client_for_raildata_commute(
    hass: HomeAssistant,
    entry: NJTransitConfigEntry,
    origin: str,
    destination: str | None,
) -> tuple[RailDataClient, CoordinatorStore]:
    """Return the shared client and store that a RailData commute uses.

    The account entry makes the store. A commute never makes it; a commute
    only uses a store that already exists. If the account is not loaded yet,
    setup tries again later. It does not make a second store with no
    credentials. Home Assistant's own retry delay controls when it tries
    again. A commute that gets here before its account is ready does not use
    the store yet. So a later reload or removal of the account
    (`_async_unload_account_entry`) does not reload it. It tries again on its
    own schedule, and when the account is ready, setup works with nothing
    more to do.
    """
    account_entry = account_entry_for(hass, entry)
    if account_entry is None or account_entry.state is not ConfigEntryState.LOADED:
        raise ConfigEntryNotReady("The RailData account for this commute is not loaded")

    async with hass.data.setdefault(_SETUP_LOCK, asyncio.Lock()):
        key = account_entry.runtime_data.store_key
        store = store_for(hass, key)
        if store is None:
            # The account shows as loaded, but its store is not there. A
            # reload occurred between the state check above and here. If the
            # commute continued with no store, it would stop working with no
            # error.
            raise ConfigEntryNotReady("The RailData account's store is not ready")

        client = store.client
        assert isinstance(client, RailDataClient)
        # The entry stores the title and the code. Both APIs use the same
        # code. When the code gives this pair to the client, the client does
        # not need to find the title in a station list, which can spell the
        # name differently from the name used at setup.
        client.remember(origin, entry.data[CONF_ORIGIN_ID])
        if destination and CONF_DESTINATION_ID in entry.data:
            client.remember(destination, entry.data[CONF_DESTINATION_ID])

        store.claim(entry.entry_id)

    return client, store


async def _client_for_website_commute(
    hass: HomeAssistant, entry: NJTransitConfigEntry
) -> tuple[RailSource, CoordinatorStore]:
    """Return the shared client and store for the website source.

    The website source has no account entry to make this, as RailData has.
    The first website commute that sets up makes it, for all website
    commutes after it.
    """
    key = SOURCE_WEBSITE

    # Home Assistant sets up the entries of one domain at the same time, and
    # the code to make the shared store has some `await` calls. Without a
    # lock, two commutes could both see no store and both make one. The
    # second one would replace the first, and the first entry would hold a
    # store that nothing else uses.
    async with hass.data.setdefault(_SETUP_LOCK, asyncio.Lock()):
        store = store_for(hass, key)
        if store is None:
            client = website_client(hass)
            static = StaticCoordinator(hass, client)
            status = SystemStatusCoordinator(
                hass,
                client,
                "system status",
                _interval(entry, CONF_STATUS_INTERVAL, DEFAULT_STATUS_INTERVAL),
            )
            try:
                await static.async_first_refresh()
                await status.async_first_refresh()
            except BaseException:
                await status.async_shutdown()
                await static.async_shutdown()
                raise
            store = CoordinatorStore(client=client, static=static, status=status)
            store.adopt(hass, static)
            store.adopt(hass, status)
            register_store(hass, key, store)
        else:
            client = store.client

        store.claim(entry.entry_id)

    return client, store


async def _async_unload_commute_entry(
    hass: HomeAssistant, entry: NJTransitConfigEntry
) -> bool:
    """Unload a commute."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if not unloaded:
        return False

    unregister_card(hass, entry)

    key = entry.runtime_data.store_key
    store = store_for(hass, key)
    if store is None:
        return True

    await store.release_board(entry.runtime_data.origin, entry.entry_id)
    released = store.release(entry.entry_id)
    if released and store.account_entry_id is None:
        # The website store has no account that owns it. So when the last
        # commute unloads, the store stops. Only the account entry stops a
        # RailData store (`_async_unload_account_entry`), also if a commute
        # still uses it.
        await store.async_shutdown()
        forget_store(hass, key)

    return True


# Options that all entities read each time they need them. A change to one of
# these needs no reload. A reload would cost too much: it removes all entities
# and requests all trip planner pages again (about 18 requests), to make data
# that does not use the option.
HOT_OPTIONS: Final = frozenset({CONF_FAVORITE_TRAINS})


async def _async_reload_entry(hass: HomeAssistant, entry: NJTransitConfigEntry) -> None:
    """Reload when the options change, but only if a reload is necessary."""
    runtime = entry.runtime_data
    previous = runtime.options
    changed = {
        key
        for key in set(entry.options) | set(previous)
        if entry.options.get(key) != previous.get(key)
    }
    runtime.options = dict(entry.options)

    if not changed:
        return

    if changed <= HOT_OPTIONS:
        # Tell the entities to update, so that they show the new value at
        # once. Also let the progress coordinator select again the train to
        # follow.
        runtime.board.async_update_listeners()
        await runtime.progress.async_request_refresh()
        return

    await hass.config_entries.async_reload(entry.entry_id)
