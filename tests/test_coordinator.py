"""What the coordinators do when something fails.

test_init.py tests the normal cases. These tests check what occurs when the
endpoint does not work correctly. For an API with no documentation, this is
not a rare case. It will occur over time. This is where the integration
continues to work with less data, or stops working.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import UpdateFailed
from pytest_homeassistant.test_util.aiohttp import (
    AiohttpClientMocker,
)

from custom_components.njtransit.api.client import NJTransitClient
from custom_components.njtransit.api.parsing import TZ, now_local
from custom_components.njtransit.coordinator import (
    ROUTE_REFRESH_AT,
    DepartureCoordinator,
    ProgressCoordinator,
    RouteCoordinator,
    StaticCoordinator,
    SystemStatusCoordinator,
    store_for,
    until_next,
)

from .conftest import install_api_mock
from .test_init import HOBOKEN, NY_PENN, SHORT_HILLS, make_entry, setup_entry

CAPTURED_AT = datetime(2026, 8, 3, 8, 20, tzinfo=TZ)

WAF_REJECTION = {"status": 400, "message": "Malformed request"}
SCHEMA_DRIFT = {"data": {"errors": [{"message": 'Cannot query field "whatever"'}]}}

# These tests call _async_update_data directly, so the interval only needs to
# be a valid timedelta. Nothing uses it to schedule.
POLL = timedelta(seconds=60)


@pytest.fixture(name="at_capture_time", autouse=True)
def at_capture_time_fixture(freezer: FrozenDateTimeFactory) -> None:
    """Freeze the clock at the moment the fixtures were recorded."""
    freezer.move_to(CAPTURED_AT)


def client(hass: HomeAssistant) -> NJTransitClient:
    """Return a client that uses Home Assistant's shared session."""
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    return NJTransitClient(async_get_clientsession(hass))


class TestErrorTranslation:
    """Each coordinator changes an API failure into UpdateFailed.

    If a NJTransitError were not changed, the coordinator would fail, but the
    message would not go to the log. So this difference is important.
    """

    @pytest.mark.parametrize(
        ("override", "reason"),
        [
            (TimeoutError(), "unreachable"),
            (WAF_REJECTION, "WAF rejection"),
            (SCHEMA_DRIFT, "schema drift"),
        ],
        ids=["unreachable", "waf", "drift"],
    )
    async def test_status_coordinator(
        self,
        hass: HomeAssistant,
        aioclient_mock: AiohttpClientMocker,
        override: Any,
        reason: str,
    ) -> None:
        install_api_mock(aioclient_mock, {"SystemStatus": override})
        coordinator = SystemStatusCoordinator(hass, client(hass), "system status", POLL)

        with pytest.raises(UpdateFailed):
            await coordinator._async_update_data()

    @pytest.mark.parametrize(
        "override",
        [TimeoutError(), WAF_REJECTION, SCHEMA_DRIFT],
        ids=["unreachable", "waf", "drift"],
    )
    async def test_board_coordinator(
        self,
        hass: HomeAssistant,
        aioclient_mock: AiohttpClientMocker,
        override: Any,
    ) -> None:
        install_api_mock(aioclient_mock, {"TrainDepartureScreens": override})
        coordinator = DepartureCoordinator(hass, client(hass), SHORT_HILLS, POLL)

        with pytest.raises(UpdateFailed):
            await coordinator._async_update_data()

    @pytest.mark.parametrize(
        "override",
        [TimeoutError(), WAF_REJECTION, SCHEMA_DRIFT],
        ids=["unreachable", "waf", "drift"],
    )
    async def test_static_coordinator(
        self,
        hass: HomeAssistant,
        aioclient_mock: AiohttpClientMocker,
        override: Any,
    ) -> None:
        install_api_mock(aioclient_mock, {"TrainScheduleStationsRailForDV": override})
        coordinator = StaticCoordinator(hass, client(hass))

        with pytest.raises(UpdateFailed):
            await coordinator._async_update_data()


class TestRouteDegradation:
    """The route coordinator does not raise an error when it fails.

    All the other coordinators become unavailable when they fail. This one
    must not. The integration can work without the destination filter,
    because `usable_departures` also matches by label. It cannot work without
    the entity.
    """

    async def test_a_failure_is_reported_as_incomplete(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        install_api_mock(aioclient_mock, {"TripPlannerSchedule": TimeoutError()})
        coordinator = RouteCoordinator(hass, client(hass), SHORT_HILLS, NY_PENN)

        data = await coordinator._async_update_data()

        assert data.complete is False
        assert data.train_ids == frozenset()

    async def test_no_service_is_not_a_failure(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """A pair with no service and a wrong name give the same general error.

        The config flow checks the names before setup, so here this error
        means no service, and the coordinator does not raise it.
        """
        install_api_mock(
            aioclient_mock,
            {"TripPlannerSchedule": {"data": {"getTripPlannerSchedule": None}}},
        )
        coordinator = RouteCoordinator(hass, client(hass), SHORT_HILLS, NY_PENN)

        data = await coordinator._async_update_data()

        assert data.train_ids == frozenset()

    async def test_a_later_failure_keeps_the_previous_filter(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """With an empty filter, all entities would show the whole board.

        An old filter is a little wrong. No filter is very wrong.
        """
        install_api_mock(aioclient_mock)
        coordinator = RouteCoordinator(hass, client(hass), SHORT_HILLS, NY_PENN)
        first = await coordinator._async_update_data()
        assert first.train_ids
        coordinator.async_set_updated_data(first)

        aioclient_mock.clear_requests()
        install_api_mock(aioclient_mock, {"TripPlannerSchedule": TimeoutError()})
        second = await coordinator._async_update_data()

        assert second.train_ids == first.train_ids
        assert second.complete is False


class TestBoardSharing:
    """More reference counting cases, in addition to the two in test_init."""

    async def test_releasing_an_unknown_station_is_a_no_op(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """Unload must work also when nothing was claimed."""
        install_api_mock(aioclient_mock)
        entry = make_entry()
        await setup_entry(hass, entry)

        store = store_for(hass)
        assert store is not None

        await store.release_board("Nowhere", entry.entry_id)
        assert SHORT_HILLS in store.boards

    async def test_releasing_twice_is_harmless(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        install_api_mock(aioclient_mock)
        first = make_entry()
        second = make_entry(destination=HOBOKEN, destination_id="HB")
        await setup_entry(hass, first)
        await setup_entry(hass, second)

        store = store_for(hass)
        assert store is not None

        await store.release_board(SHORT_HILLS, first.entry_id)
        await store.release_board(SHORT_HILLS, first.entry_id)

        assert SHORT_HILLS in store.boards, "the second commute lost its board"


class TestProgressCoordinator:
    """Follow one train, and know when not to."""

    async def test_returns_none_without_a_train_to_follow(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """No request. This keeps the number of requests low.

        You cannot get the stop list for many trains in one request, so to
        follow each train would need one request for each. Because the code
        skips the request when no train is near, we can follow single
        trains.
        """
        mocker = AiohttpClientMocker()
        called = install_api_mock(mocker)
        session = mocker.create_session(asyncio.get_running_loop())
        try:
            coordinator = ProgressCoordinator(
                hass,
                NJTransitClient(session),
                lambda _following: None,
                timedelta(minutes=1),
            )
            await coordinator.async_refresh()
            assert coordinator.data is None
            assert "TrainStopList" not in called
        finally:
            await session.close()

    async def test_the_chooser_is_told_which_run_is_being_followed(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """Without it, the chooser cannot keep a train that has left.

        The board removes a train when it leaves. So a chooser that sees only
        the board would follow the next favorite train while a person is on
        the previous one.
        """
        seen: list[str | None] = []

        def pick(following: Any) -> str | None:
            seen.append(following.train_id if following else None)
            return "6320"

        mocker = AiohttpClientMocker()
        install_api_mock(mocker)
        session = mocker.create_session(asyncio.get_running_loop())
        try:
            coordinator = ProgressCoordinator(
                hass, NJTransitClient(session), pick, timedelta(minutes=1)
            )
            await coordinator.async_refresh()
            await coordinator.async_refresh()
        finally:
            await session.close()

        assert seen == [None, "6320"], "the second poll forgot what it was following"

    async def test_a_train_not_running_today_is_not_a_failure(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """Normal on a weekend, or after a change to the timetable."""
        mocker = AiohttpClientMocker()
        install_api_mock(
            mocker, {"TrainStopList": {"data": {"getTrainStopList": None}}}
        )
        session = mocker.create_session(asyncio.get_running_loop())
        try:
            coordinator = ProgressCoordinator(
                hass,
                NJTransitClient(session),
                lambda _following: "9999",
                timedelta(minutes=1),
            )
            await coordinator.async_refresh()
            assert coordinator.last_update_success is True
            assert coordinator.data is None
        finally:
            await session.close()


class TestRouteRefreshCadence:
    """The route updates at a fixed time early in the morning, not setup + 24h."""

    @pytest.mark.parametrize(
        ("now", "expected"),
        [
            # Before that time: later today.
            (datetime(2026, 9, 14, 0, 30, tzinfo=TZ), timedelta(hours=1, minutes=15)),
            # After that time: tomorrow.
            (datetime(2026, 9, 14, 15, 0, tzinfo=TZ), timedelta(hours=10, minutes=45)),
            # At that time: a full day, never zero.
            (datetime(2026, 9, 14, 1, 45, tzinfo=TZ), timedelta(days=1)),
        ],
    )
    def test_until_next(self, now: datetime, expected: timedelta) -> None:
        assert until_next(ROUTE_REFRESH_AT, now) == expected

    async def test_a_refresh_schedules_the_next_for_the_morning(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        install_api_mock(aioclient_mock)
        entry = make_entry()
        await setup_entry(hass, entry)

        interval = entry.runtime_data.route.update_interval
        assert interval is not None
        assert timedelta(0) < interval <= timedelta(days=1)
        assert interval == until_next(ROUTE_REFRESH_AT, now_local())
