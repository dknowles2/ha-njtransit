"""Setup, teardown, and coordinator sharing.

The reference counting here is the most difficult part of the integration. Two
commutes from the same station must share one board poll, and if you unload one
of them, the other must keep the board. Both directions are tested. An error
in one direction leaves a coordinator that polls for nothing. An error in the
other breaks the entry that stays, with no message.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState, current_entry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant.test_util.aiohttp import (
    AiohttpClientMocker,
)

from custom_components.njtransit import (
    async_setup_entry as njtransit_setup_entry,
)
from custom_components.njtransit.api.models import TrainRun
from custom_components.njtransit.api.parsing import TZ, parse_stops
from custom_components.njtransit.const import (
    CONF_DEPARTURE_COUNT,
    CONF_DEPARTURE_INTERVAL,
    CONF_DESTINATION,
    CONF_DESTINATION_ID,
    CONF_FAVORITE_TRAINS,
    CONF_ORIGIN,
    CONF_ORIGIN_ID,
    DOMAIN,
    MIN_INTERVAL,
)
from custom_components.njtransit.coordinator import NJTransitCoordinator, store_for

from .conftest import install_api_mock, load_fixture

SHORT_HILLS = "Short Hills Station"
NY_PENN = "New York Penn Station"
HOBOKEN = "Hoboken Terminal"


def make_entry(
    origin: str = SHORT_HILLS,
    origin_id: str = "RT",
    destination: str | None = NY_PENN,
    destination_id: str = "NY",
    options: dict[str, Any] | None = None,
) -> MockConfigEntry:
    """Return a config entry for one commute."""
    data: dict[str, Any] = {CONF_ORIGIN: origin, CONF_ORIGIN_ID: origin_id}
    if destination:
        data[CONF_DESTINATION] = destination
        data[CONF_DESTINATION_ID] = destination_id

    unique_id = f"{origin_id}-{destination_id}" if destination else origin_id
    return MockConfigEntry(
        domain=DOMAIN,
        title=f"{origin} to {destination}" if destination else origin,
        data=data,
        options=options or {},
        unique_id=unique_id,
    )


async def setup_entry(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Add a config entry and set it up."""
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


class TestSetup:
    """Entry setup."""

    async def test_sets_up(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        install_api_mock(aioclient_mock)
        entry = make_entry()
        await setup_entry(hass, entry)

        assert entry.state is ConfigEntryState.LOADED
        assert entry.runtime_data.origin == SHORT_HILLS
        assert entry.runtime_data.destination == NY_PENN

    async def test_deletes_the_retired_track_history(
        self,
        hass: HomeAssistant,
        aioclient_mock: AiohttpClientMocker,
        hass_storage: dict[str, Any],
    ) -> None:
        """The file of the removed recorder is removed too.

        It was the largest file that the integration ever wrote (30 days of
        all boards, for each station), and nothing reads it now.
        """
        hass_storage["njtransit.track_history"] = {
            "version": 1,
            "key": "njtransit.track_history",
            "data": {"stations": {"Short Hills Station": {}}},
        }
        install_api_mock(aioclient_mock)
        await setup_entry(hass, make_entry())

        assert "njtransit.track_history" not in hass_storage

    async def test_sets_up_with_no_retired_history_to_delete(
        self,
        hass: HomeAssistant,
        aioclient_mock: AiohttpClientMocker,
        hass_storage: dict[str, Any],
    ) -> None:
        """A new installation, or each start after the first, has no file."""
        assert "njtransit.track_history" not in hass_storage
        install_api_mock(aioclient_mock)
        entry = make_entry()
        await setup_entry(hass, entry)

        assert entry.state is ConfigEntryState.LOADED

    async def test_resolves_the_destination_train_set(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """The board filter comes from the planner, not the label."""
        install_api_mock(aioclient_mock)
        entry = make_entry()
        await setup_entry(hass, entry)

        route = entry.runtime_data.route.data
        assert route is not None
        # Check the exact set, not only that it is not empty. "Some trains were
        # found" passes when the filter found the wrong trains, and this test
        # must find that failure. The data has three trips, and only one is a
        # direct train: 411 changes to 6628 at Summit, and 480 continues by
        # bus. `assert route.train_ids` passed when the direct-only filter
        # (SPEC §2.7) kept one train and also when it kept all four, so it
        # could not show that the filter worked.
        assert route.train_ids == frozenset({"6328"})
        assert route.complete

    async def test_entry_without_a_destination_skips_route_resolution(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        install_api_mock(aioclient_mock)
        called = install_api_mock(aioclient_mock)
        entry = make_entry(destination=None)
        await setup_entry(hass, entry)

        assert entry.state is ConfigEntryState.LOADED
        assert "TripPlannerSchedule" not in called

    async def test_unreachable_endpoint_retries_setup(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """Setup can try again after a transport failure, so it must not fail finally."""
        install_api_mock(aioclient_mock, {"SystemStatus": TimeoutError()})
        entry = make_entry()
        await setup_entry(hass, entry)

        assert entry.state is ConfigEntryState.SETUP_RETRY


class TestIntervals:
    """Poll interval."""

    async def test_options_drive_the_interval(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        install_api_mock(aioclient_mock)
        entry = make_entry(options={CONF_DEPARTURE_INTERVAL: 300})
        await setup_entry(hass, entry)

        interval = entry.runtime_data.board.update_interval
        assert interval is not None
        assert interval.total_seconds() == 300

    async def test_interval_is_floored_at_the_vendor_cadence(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """Responses have a 30s cache time. A faster poll gets no new data."""
        install_api_mock(aioclient_mock)
        entry = make_entry(options={CONF_DEPARTURE_INTERVAL: 1})
        await setup_entry(hass, entry)

        interval = entry.runtime_data.board.update_interval
        assert interval is not None
        assert interval.total_seconds() == MIN_INTERVAL


class TestCoordinatorSharing:
    """Reference counting across entries."""

    async def test_two_commutes_from_one_origin_share_a_board(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """If not, Short Hills is polled two times for no reason."""
        install_api_mock(aioclient_mock)
        to_ny = make_entry()
        to_hoboken = make_entry(destination=HOBOKEN, destination_id="HB")
        await setup_entry(hass, to_ny)
        await setup_entry(hass, to_hoboken)

        assert to_ny.runtime_data.board is to_hoboken.runtime_data.board

        store = store_for(hass)
        assert store is not None
        assert list(store.boards) == [SHORT_HILLS]

    async def test_reloading_the_entry_that_built_the_store_leaves_it_running(
        self,
        hass: HomeAssistant,
        aioclient_mock: AiohttpClientMocker,
        freezer: FrozenDateTimeFactory,
    ) -> None:
        """The shared coordinators must stay after the entry that made them goes.

        Home Assistant connects a coordinator to the entry that is being set
        up, and stops it when that entry unloads. The first commute that is
        set up makes the alert feed, the reference data and its own board for
        all commutes. So a reload of it (an options change, a reconfigure)
        stopped the polls for all other commutes, with no message. Their
        sensors became unavailable, but their entries still showed as loaded.
        We saw this live: one commute changed to the other source at night,
        and the other commute did not work until the reload the next
        morning.
        """
        called = install_api_mock(aioclient_mock)
        first = make_entry()
        second = make_entry(destination=HOBOKEN, destination_id="HB")
        await setup_entry(hass, first)
        await setup_entry(hass, second)
        board = second.runtime_data.board
        status = second.runtime_data.status
        assert board is first.runtime_data.board

        assert await hass.config_entries.async_reload(first.entry_id)
        await hass.async_block_till_done()

        # The remaining entry's coordinators are the same objects, and they
        # still poll. Check the board and the alert feed, not only some
        # request. A coordinator for one entry that polls alone would make a
        # simple request count increase while the shared ones are stopped.
        assert second.runtime_data.board is board
        assert second.runtime_data.status is status
        boards = called.count("TrainDepartureScreens")
        alerts = called.count("SystemStatus")
        freezer.tick(130)
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        assert called.count("TrainDepartureScreens") > boards
        assert called.count("SystemStatus") > alerts
        assert board.last_update_success
        state = hass.states.get(
            "sensor.short_hills_station_to_hoboken_terminal_next_departure"
        )
        assert state is not None
        assert state.state != "unavailable"

    async def test_unloading_the_last_entry_stops_the_shared_coordinators(
        self,
        hass: HomeAssistant,
        aioclient_mock: AiohttpClientMocker,
        freezer: FrozenDateTimeFactory,
    ) -> None:
        """They are not connected to an entry, so the store must stop them."""
        called = install_api_mock(aioclient_mock)
        entry = make_entry()
        await setup_entry(hass, entry)

        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()

        polls = len(called)
        freezer.tick(130)
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        assert len(called) == polls
        assert store_for(hass) is None

    async def test_concurrent_setup_still_shares_one_store(
        self,
        hass: HomeAssistant,
        aioclient_mock: AiohttpClientMocker,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Home Assistant sets up the entries of a domain at the same time.

        All other tests here set them up one after the other. That is why
        nobody saw this: the code that makes the shared store awaits many
        times. So when both run at the same time, both entries find no store,
        both make one, and the second one is kept. The first entry then has
        a store that nothing else uses.

        This is a real problem. It causes two polls of the system alert feed,
        and commutes from one station do not share a board.
        """
        install_api_mock(aioclient_mock)

        # The mock transport never suspends, so a plain gather runs all of each
        # setup, and the race cannot occur. Real setup waits for the network
        # here. This test can fail only because it forces one yield inside the
        # critical section. Without it, the test passes when the lock is
        # removed. The first refresh of the shared coordinators is inside that
        # section, and that is where real setup waits for the network.
        original = NJTransitCoordinator.async_first_refresh

        async def slow_refresh(self: NJTransitCoordinator[Any]) -> None:
            await asyncio.sleep(0)
            await original(self)

        monkeypatch.setattr(NJTransitCoordinator, "async_first_refresh", slow_refresh)

        outbound = make_entry()
        inbound = make_entry(
            origin=NY_PENN,
            origin_id="NY",
            destination=SHORT_HILLS,
            destination_id="RT",
        )
        # The test calls the module's setup directly, not through
        # `hass.config_entries.async_setup`. Two calls to that at the same time
        # conflict in Home Assistant's entry state machine, and can raise
        # OperationNotAllowed, depending on the order of tasks. That failure
        # tells nothing about the code that we test. Platform forwarding is
        # replaced for the same reason: this test is about the store.
        outbound.add_to_hass(hass)
        inbound.add_to_hass(hass)

        # Setup serves the Lovelace card, so it needs the dependencies in the
        # manifest. A direct call to the module skips the code that would set
        # them up. The card registration also runs at the same time here, on
        # purpose: the second entry must not try to register the same static
        # path.
        assert await async_setup_component(hass, "frontend", {})

        async def no_platforms(*args: Any, **kwargs: Any) -> None:
            return None

        monkeypatch.setattr(
            hass.config_entries, "async_forward_entry_setups", no_platforms
        )

        # `async_config_entry_first_refresh` reads the entry from a ContextVar
        # that `hass.config_entries.async_setup` usually sets. Each coroutine
        # in the gather runs as a separate task with its own copy of the
        # context, so this value is for each entry, not shared.
        async def setup(entry: MockConfigEntry) -> bool:
            current_entry.set(entry)
            # `async_config_entry_first_refresh` runs only in this state.
            # `hass.config_entries.async_setup` usually sets it.
            entry.mock_state(hass, ConfigEntryState.SETUP_IN_PROGRESS)
            return await njtransit_setup_entry(hass, entry)

        await asyncio.gather(setup(outbound), setup(inbound))

        assert outbound.runtime_data.status is inbound.runtime_data.status
        assert outbound.runtime_data.static is inbound.runtime_data.static

        # Nothing unloaded these, so their refresh timers continue after the test.
        store = store_for(hass)
        assert store is not None
        shared: list[DataUpdateCoordinator[Any]] = [
            store.static,
            store.status,
            *store.boards.values(),
        ]
        for coordinator in shared:
            await coordinator.async_shutdown()
        for entry in (outbound, inbound):
            await entry.runtime_data.route.async_shutdown()
            await entry.runtime_data.progress.async_shutdown()

    async def test_different_origins_get_their_own_boards(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        install_api_mock(aioclient_mock)
        outbound = make_entry()
        inbound = make_entry(
            origin=NY_PENN,
            origin_id="NY",
            destination=SHORT_HILLS,
            destination_id="RT",
        )
        await setup_entry(hass, outbound)
        await setup_entry(hass, inbound)

        assert outbound.runtime_data.board is not inbound.runtime_data.board

        store = store_for(hass)
        assert store is not None
        assert set(store.boards) == {SHORT_HILLS, NY_PENN}

    async def test_status_feed_is_shared(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """The alert feed is for the whole system, not for each station."""
        install_api_mock(aioclient_mock)
        first = make_entry()
        second = make_entry(
            origin=NY_PENN, origin_id="NY", destination=HOBOKEN, destination_id="HB"
        )
        await setup_entry(hass, first)
        await setup_entry(hass, second)

        assert first.runtime_data.status is second.runtime_data.status
        assert first.runtime_data.static is second.runtime_data.static

    async def test_unloading_one_keeps_the_shared_board_alive(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """The bug that this code exists to prevent."""
        install_api_mock(aioclient_mock)
        to_ny = make_entry()
        to_hoboken = make_entry(destination=HOBOKEN, destination_id="HB")
        await setup_entry(hass, to_ny)
        await setup_entry(hass, to_hoboken)

        await hass.config_entries.async_unload(to_ny.entry_id)
        await hass.async_block_till_done()

        store = store_for(hass)
        assert store is not None
        assert SHORT_HILLS in store.boards, "the surviving commute lost its board"
        assert to_hoboken.state is ConfigEntryState.LOADED

    async def test_unloading_the_last_entry_tears_everything_down(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """The other direction: nothing must continue to poll."""
        install_api_mock(aioclient_mock)
        to_ny = make_entry()
        to_hoboken = make_entry(destination=HOBOKEN, destination_id="HB")
        await setup_entry(hass, to_ny)
        await setup_entry(hass, to_hoboken)

        await hass.config_entries.async_unload(to_ny.entry_id)
        await hass.config_entries.async_unload(to_hoboken.entry_id)
        await hass.async_block_till_done()

        assert store_for(hass) is None

    async def test_unload_and_set_up_again(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """A reload must not leave a store that is only partly released."""
        install_api_mock(aioclient_mock)
        entry = make_entry()
        await setup_entry(hass, entry)

        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        assert entry.state is ConfigEntryState.LOADED
        store = store_for(hass)
        assert store is not None
        assert list(store.boards) == [SHORT_HILLS]


class TestRouteDegradation:
    """When the destination filter fails, the integration continues."""

    async def test_planner_failure_does_not_block_setup(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """It is better to lose the better filter than to lose all departures."""
        install_api_mock(
            aioclient_mock,
            {"TripPlannerSchedule": {"data": {"getTripPlannerSchedule": None}}},
        )
        entry = make_entry()
        await setup_entry(hass, entry)

        assert entry.state is ConfigEntryState.LOADED
        route = entry.runtime_data.route.data
        assert route is not None
        assert route.complete is False
        assert route.train_ids == frozenset()


@pytest.mark.parametrize("destination", [NY_PENN, None])
async def test_unload_is_clean(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    destination: str | None,
) -> None:
    """Unload works with a destination and with no destination."""
    install_api_mock(aioclient_mock)
    entry = make_entry(destination=destination)
    await setup_entry(hass, entry)

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED


class TestOptionReloads:
    """Which option changes reload the entry, and which do not."""

    async def test_changing_favorites_does_not_reload(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """Entities read favorites each time, so a reload gives nothing.

        A reload gets all the trip planner pages again, and makes all
        entities empty for a short time. That is a large change for an option
        that no coordinator uses.
        """
        install_api_mock(aioclient_mock)
        entry = make_entry()
        await setup_entry(hass, entry)

        before = entry.runtime_data
        sensor = hass.states.get(
            "sensor.short_hills_station_to_new_york_penn_station_next_departure"
        )
        assert sensor is not None and sensor.state not in ("unknown", "unavailable")

        hass.config_entries.async_update_entry(
            entry, options={**entry.options, CONF_FAVORITE_TRAINS: ["6624"]}
        )
        await hass.async_block_till_done()

        # The same runtime object means that the entry was never unloaded.
        assert entry.runtime_data is before
        after = hass.states.get(
            "sensor.short_hills_station_to_new_york_penn_station_next_departure"
        )
        assert after is not None and after.state == sensor.state
        # And the new value is used.
        favorite = hass.states.get(
            "sensor.short_hills_station_to_new_york_penn_station_next_favorite"
        )
        assert favorite is not None
        assert favorite.attributes["favorites"] == ["6624"]

    async def test_changing_departure_count_does_reload(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """This one changes the number of entities, so it must reload."""
        install_api_mock(aioclient_mock)
        entry = make_entry()
        await setup_entry(hass, entry)

        before = entry.runtime_data
        hass.config_entries.async_update_entry(
            entry, options={**entry.options, CONF_DEPARTURE_COUNT: 5}
        )
        await hass.async_block_till_done()

        assert entry.runtime_data is not before
        created = [
            state
            for state in hass.states.async_all("sensor")
            if "departure" in state.entity_id and "next_favorite" not in state.entity_id
        ]
        assert len(created) == 5


async def test_the_progress_coordinator_follows_a_favorite(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """`pick_favorite` finds one. No test did this before.

    It uses only the lookahead window. With morning data and a real clock,
    all departures move to tomorrow, and it returns None at the first
    comparison. The test passed, but never ran the important branch. With
    the clock at the recording time, the success path can run.
    """
    freezer.move_to(datetime(2026, 8, 3, 8, 20, tzinfo=TZ))
    install_api_mock(aioclient_mock)
    entry = make_entry(options={CONF_FAVORITE_TRAINS: ["6624"]})
    await setup_entry(hass, entry)

    run = entry.runtime_data.progress.data
    assert run is not None
    # Check which train it followed, not only that it followed one. The
    # board's first departure is not 6624, so "it followed a train" would
    # pass for a picker that ignored favorites.
    assert run.train_id == "6624"


async def test_the_origin_coordinates_reach_the_favourite_sensor(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Without them, an automation cannot ask "am I near the station".

    They are on the favorite sensor, because automations use that entity.
    `favorites` is on it for the same reason.
    """
    install_api_mock(aioclient_mock)
    await setup_entry(hass, make_entry())

    state = hass.states.get(
        "sensor.short_hills_station_to_new_york_penn_station_next_favorite"
    )
    assert state is not None
    assert state.attributes["origin_latitude"] == pytest.approx(40.725249)
    assert state.attributes["origin_longitude"] == pytest.approx(-74.323751)


async def test_setup_survives_the_coordinate_lookup_failing(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Distance data is an extra on a commute that works.

    The attributes are absent, not zero. `0, 0` is a real place in the
    Atlantic, and a distance from it would be very large, with no warning.
    That would mean "you are never near the station", not "this is not
    known", and it would stop all notifications.
    """
    install_api_mock(aioclient_mock, {"TripPlannerAlternates": TimeoutError()})
    entry = make_entry()
    await setup_entry(hass, entry)

    assert entry.state is ConfigEntryState.LOADED
    state = hass.states.get(
        "sensor.short_hills_station_to_new_york_penn_station_next_favorite"
    )
    assert state is not None
    assert "origin_latitude" not in state.attributes


async def test_the_train_you_boarded_is_not_swapped_for_the_next_one(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """After the train leaves, the board does not show it.

    The departure board removes a train when it leaves. So a chooser that
    reads the board again at each poll finds nothing to follow, and it stops
    at the trip that someone is on. In the recorded run, the train has passed
    Short Hills and New York Penn is ahead. This is the period that this code
    must cover.
    """
    freezer.move_to(datetime(2026, 8, 3, 8, 20, tzinfo=TZ))
    install_api_mock(aioclient_mock)
    entry = make_entry(options={CONF_FAVORITE_TRAINS: ["6624"]})
    await setup_entry(hass, entry)
    assert entry.runtime_data.progress.data is not None

    # After the lookahead window, so the picker would select nothing on the board now.
    freezer.move_to(datetime(2026, 8, 3, 9, 0, tzinfo=TZ))
    await entry.runtime_data.progress.async_refresh()

    run = entry.runtime_data.progress.data
    assert run is not None, "the tracker let go of the train mid-journey"
    assert run.train_id == "6624"


async def test_following_stops_well_after_the_train_should_have_arrived(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A feed that stops changing must not keep the tracker forever.

    Nothing else ends the follow: the train passes the destination only when
    the stop list says so, and a list that stopped never says so. With no
    limit, that is one request each minute for a trip that ended hours ago.

    The limit starts when the follow started, not at the scheduled arrival.
    This is necessary: stop list times are clock times with no date, and they
    move to tomorrow after they pass (SPEC §3.6). So a limit from the arrival
    time moves forward as fast as the clock, and never ends. An earlier
    version of this test failed because of this.

    The favorite here is not on the board, so only the latch can keep the
    tracker.
    """
    freezer.move_to(datetime(2026, 8, 3, 8, 30, tzinfo=TZ))
    install_api_mock(aioclient_mock)
    entry = make_entry(options={CONF_FAVORITE_TRAINS: ["9999"]})
    await setup_entry(hass, entry)
    assert entry.runtime_data.progress.data is None

    # Give it a train during its trip: origin passed, destination still ahead.
    entry.runtime_data.progress.async_set_updated_data(
        TrainRun(
            train_id="9999",
            stops=parse_stops(
                load_fixture("stop_list_6320")["data"]["getTrainStopList"],
                datetime(2026, 8, 3, 8, 28, tzinfo=TZ),
            ),
        )
    )
    await entry.runtime_data.progress.async_refresh()
    assert entry.runtime_data.progress.data is not None, "the latch never took"

    freezer.move_to(datetime(2026, 8, 3, 11, 0, tzinfo=TZ))
    await entry.runtime_data.progress.async_refresh()

    assert entry.runtime_data.progress.data is None


async def test_no_favorite_in_the_window_follows_nothing(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The early return that stops one request each minute."""
    freezer.move_to(datetime(2026, 8, 3, 8, 20, tzinfo=TZ))
    install_api_mock(aioclient_mock)
    entry = make_entry(options={CONF_FAVORITE_TRAINS: ["9999"]})
    await setup_entry(hass, entry)

    assert entry.runtime_data.progress.data is None


async def test_a_favourite_matches_whatever_case_the_board_uses(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Train IDs are strings, and not all of them are digits.

    With numeric IDs, you cannot see the case handling in `pick_favorite`. If
    it were removed, no other test would fail. Trenton's board has Amtrak
    trains like `A79`. There, a favorite stored in uppercase would never
    match, with no error.
    """
    freezer.move_to(datetime(2026, 8, 3, 8, 20, tzinfo=TZ))
    payload = load_fixture("departures_short_hills_disruption")
    for item in payload["data"]["getTrainDepartureScreens"]["items"]:
        if item["trainID"] == "6624":
            item["trainID"] = "a624"

    install_api_mock(aioclient_mock, {"TrainDepartureScreens": payload})
    entry = make_entry(options={CONF_FAVORITE_TRAINS: ["A624"]})
    await setup_entry(hass, entry)

    run = entry.runtime_data.progress.data
    assert run is not None, "an uppercase favourite did not match a lowercase board"


async def test_noop_options_update_does_not_reload(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Options submitted with no change must not start a full reload."""
    install_api_mock(aioclient_mock)
    entry = make_entry()
    await setup_entry(hass, entry)

    before = entry.runtime_data
    hass.config_entries.async_update_entry(entry, options=dict(entry.options))
    await hass.async_block_till_done()

    assert entry.runtime_data is before


async def test_failed_board_refresh_does_not_poison_cache_and_rolls_back(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A failed first board refresh must not keep a broken coordinator or leave claims."""
    from custom_components.njtransit.coordinator import store_for

    install_api_mock(aioclient_mock, {"TrainDepartureScreens": TimeoutError()})
    entry = make_entry()
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert store_for(hass) is None

    aioclient_mock.clear_requests()
    install_api_mock(aioclient_mock)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    reloaded = hass.config_entries.async_get_entry(entry.entry_id)
    assert reloaded is not None
    assert reloaded.state is ConfigEntryState.LOADED
    store = store_for(hass)
    assert store is not None
    assert entry.runtime_data.origin in store.boards


async def test_concurrent_setup_sharing_origin_builds_one_board(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Two commutes with the same origin set up at the same time must share one board."""
    import asyncio

    from custom_components.njtransit.coordinator import store_for

    install_api_mock(aioclient_mock)
    first = make_entry(destination=NY_PENN)
    second = make_entry(destination="Hoboken Terminal", destination_id="HB")
    first.add_to_hass(hass)
    second.add_to_hass(hass)

    results = await asyncio.gather(
        hass.config_entries.async_setup(first.entry_id),
        hass.config_entries.async_setup(second.entry_id),
    )
    await hass.async_block_till_done()

    assert all(results)
    assert first.runtime_data.board is second.runtime_data.board
    store = store_for(hass)
    assert store is not None
    assert len(store.boards) == 1


async def test_website_setup_shuts_down_static_if_status_fails(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """If the first status refresh fails, the static coordinator must stop correctly."""
    from unittest.mock import AsyncMock, patch

    from custom_components.njtransit.coordinator import StaticCoordinator

    install_api_mock(aioclient_mock, {"SystemStatus": TimeoutError()})
    entry = make_entry()
    entry.add_to_hass(hass)

    with patch.object(
        StaticCoordinator, "async_shutdown", new_callable=AsyncMock
    ) as shutdown:
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert shutdown.await_count >= 1
