"""The position of a train on its route.

The recorded data is train 6320 during its trip: it left three stops, it
passed Short Hills, and New York Penn is still ahead. This is why we use it.
"How far away is it" and "has it already left" are different questions, and
it is easy to give a wrong answer to the second one.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

import pytest
from homeassistant.core import HomeAssistant

from custom_components.njtransit.api.models import TrainRun, TrainStatus
from custom_components.njtransit.api.parsing import TZ, parse_stops

from .conftest import load_payload

CAPTURED_AT = datetime(2026, 8, 4, 8, 28, tzinfo=TZ)


def run() -> TrainRun:
    """Return the recorded run."""
    return TrainRun(
        train_id="6320",
        stops=parse_stops(
            load_payload("stop_list_6320", "getTrainStopList"), CAPTURED_AT
        ),
    )


def test_parses_every_stop() -> None:
    stops = run().stops
    assert len(stops) == 9
    assert [stop.departed for stop in stops].count(True) == 3
    assert all(stop.scheduled is not None for stop in stops)
    assert all(stop.status is TrainStatus.ON_TIME for stop in stops)


def test_position_is_the_boundary_between_departed_and_not() -> None:
    """Where the train is, not where it is scheduled to be."""
    train = run()
    assert train.last_departed is not None
    assert train.last_departed.name == "Millburn"
    assert train.next_stop is not None
    assert train.next_stop.name == "Maplewood"


def test_stops_until_counts_from_the_next_call() -> None:
    """Zero means "this station is next", not "the train is here"."""
    train = run()
    assert train.stops_until("Maplewood Station") == 0
    assert train.stops_until("South Orange Station") == 1
    assert train.stops_until("New York Penn Station") == 5


def test_a_station_already_passed_is_none_not_zero() -> None:
    """Short Hills is behind this train.

    If this returned 0, it would mean "arriving now" for a train that left
    four minutes ago. That is the difference between catching it and
    missing it.
    """
    assert run().stops_until("Short Hills Station") is None


def test_a_station_not_on_the_route_is_none() -> None:
    assert run().stops_until("Trenton Station") is None


def test_due_at_works_for_stops_behind_and_ahead() -> None:
    """Scheduled times can be read before and after the train."""
    train = run()
    behind = train.due_at("Short Hills Station")
    ahead = train.due_at("New York Penn Station")
    assert behind is not None and ahead is not None
    assert behind.strftime("%I:%M %p").lstrip("0") == "8:24 AM"
    assert ahead.strftime("%I:%M %p").lstrip("0") == "9:12 AM"


@pytest.mark.parametrize(
    ("stop_name", "station", "expected"),
    [
        ("Short Hills", "Short Hills Station", True),
        ("New York Penn Station", "New York Penn Station", True),
        ("Hoboken", "Hoboken Terminal", True),
        # `penn` matches both of these, so a stop named only "Penn Station"
        # must match neither, not both.
        ("Penn Station", "New York Penn Station", False),
        ("Penn Station", "Newark Penn Station", False),
        ("Millburn", "Short Hills Station", False),
        ("Newark Broad Street", "New York Penn Station", False),
    ],
)
def test_station_names_are_matched_across_vocabularies(
    stop_name: str, station: str, expected: bool
) -> None:
    """The stop list is a fourth set of names.

    It writes `Short Hills` where the config flow stores `Short Hills
    Station`. So one is not always a prefix of the other.
    """
    train = TrainRun(
        train_id="1",
        stops=parse_stops([{"name": stop_name, "time": "8:00 AM"}], CAPTURED_AT),
    )
    assert (train.stops_until(station) is not None) is expected


def test_rows_without_a_name_are_dropped() -> None:
    """A stop that cannot be found would make all counts wrong by one."""
    stops = parse_stops(
        [{"name": "Summit", "time": "8:20 AM"}, {"name": "", "time": "8:25 AM"}],
        CAPTURED_AT,
    )
    assert [stop.name for stop in stops] == ["Summit"]


def test_an_empty_run_answers_without_raising() -> None:
    train = TrainRun(train_id="9999")
    assert train.last_departed is None
    assert train.next_stop is None
    assert train.stops_until("Anywhere") is None
    assert train.due_at("Anywhere") is None


class TestArrivalEstimate:
    """When the train arrives, after the board no longer shows it.

    The departure board removes a train when it leaves, and a terminal never
    shows a delay (SPEC §3.8). From departure to arrival, only the stop list
    has data about the trip, so the estimate must come only from it.
    """

    def test_a_train_running_to_time_is_not_late(self) -> None:
        """The next stop is still in the future, so the train is not known to be late."""
        train = run()
        assert train.minutes_late(CAPTURED_AT) == 0
        assert train.eta_at("New York Penn Station", CAPTURED_AT) == datetime(
            2026, 8, 4, 9, 12, tzinfo=TZ
        )

    def test_an_overdue_next_stop_puts_a_floor_under_the_delay(self) -> None:
        """Maplewood was due at 8:32 and the train has not reached it.

        At 8:40, the train is surely eight minutes late. This is the only
        lateness data that is available. If we did not use it, we would show
        a schedule that is no longer true.
        """
        now = datetime(2026, 8, 4, 8, 40, tzinfo=TZ)
        train = run()
        assert train.minutes_late(now) == 8
        assert train.eta_at("New York Penn Station", now) == datetime(
            2026, 8, 4, 9, 20, tzinfo=TZ
        )

    def test_running_early_is_reported_as_on_time(self) -> None:
        """A minimum, on purpose.

        If we said that a train will get back lost time, it would be a
        guess. People read this arrival estimate when they decide whether to
        run.
        """
        now = datetime(2026, 8, 4, 8, 20, tzinfo=TZ)
        assert run().minutes_late(now) == 0

    def test_a_station_off_the_route_has_no_estimate(self) -> None:
        assert run().eta_at("Trenton Station", CAPTURED_AT) is None

    def test_an_arrived_train_has_no_next_stop_to_measure(self) -> None:
        """All stops are passed, so the train cannot be late for a stop.

        `None`, not 0: the trip has ended. That does not mean that it ended
        on time.
        """
        train = TrainRun(
            train_id="6320",
            stops=tuple(replace(stop, departed=True) for stop in run().stops),
        )
        assert train.minutes_late(CAPTURED_AT) is None
        assert train.eta_at("New York Penn Station", CAPTURED_AT) is None


class TestProgressCoordinatorErrors:
    """How ProgressCoordinator._async_update_data changes errors."""

    @pytest.mark.parametrize(
        "exc",
        [
            "connection",
            "api",
        ],
    )
    async def test_translates_transport_and_api_errors_to_update_failed(
        self, hass: HomeAssistant, exc: str
    ) -> None:
        from datetime import timedelta
        from unittest.mock import AsyncMock, MagicMock

        from homeassistant.helpers.update_coordinator import UpdateFailed

        from custom_components.njtransit.api.exceptions import (
            NJTransitAPIError,
            NJTransitConnectionError,
        )
        from custom_components.njtransit.coordinator import ProgressCoordinator

        client = MagicMock()
        err = (
            NJTransitConnectionError("offline")
            if exc == "connection"
            else NJTransitAPIError("bad payload")
        )
        client.train_run = AsyncMock(side_effect=err)
        coordinator = ProgressCoordinator(
            hass, client, lambda _run: "6624", timedelta(seconds=60)
        )
        with pytest.raises(UpdateFailed):
            await coordinator._async_update_data()

    async def test_auth_error_invokes_account_callback_and_raises_update_failed(
        self, hass: HomeAssistant
    ) -> None:
        from datetime import timedelta
        from unittest.mock import AsyncMock, MagicMock

        from homeassistant.helpers.update_coordinator import UpdateFailed

        from custom_components.njtransit.api.exceptions import NJTransitAuthError
        from custom_components.njtransit.coordinator import ProgressCoordinator

        client = MagicMock()
        client.train_run = AsyncMock(side_effect=NJTransitAuthError("rejected"))
        called: list[bool] = []
        coordinator = ProgressCoordinator(
            hass, client, lambda _run: "6624", timedelta(seconds=60)
        )
        coordinator.auth_failed = lambda: called.append(True)

        with pytest.raises(UpdateFailed, match="Credentials rejected"):
            await coordinator._async_update_data()
        assert called == [True]
