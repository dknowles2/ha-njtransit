"""Sensor platform.

The tests use the recorded disruption data, so the numbers here describe a real
Morris & Essex morning, not data that we made up.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from pytest_homeassistant.test_util.aiohttp import (
    AiohttpClientMocker,
)

from custom_components.njtransit.api.models import (
    Departure,
    DepartureBoard,
    RailLine,
    TrainRun,
    TrainStatus,
)
from custom_components.njtransit.api.parsing import (
    TZ,
    alert_line_codes,
    line_code_for_title,
    parse_stops,
)
from custom_components.njtransit.const import (
    CONF_DEPARTURE_COUNT,
    CONF_FAVORITE_TRAINS,
    DOMAIN,
)
from custom_components.njtransit.coordinator import RouteData
from custom_components.njtransit.entity import usable_departures

from .conftest import install_api_mock, load_payload
from .test_init import NY_PENN, make_entry, setup_entry
from .test_parsing import at

PREFIX = "sensor.short_hills_station_to_new_york_penn_station"

# The time when the stop list was recorded: train 6320 has left three stops,
# it has passed Short Hills, and New York Penn is still 22 minutes ahead.
RUN_CAPTURED_AT = datetime(2026, 8, 4, 8, 28, tzinfo=TZ)


@pytest.fixture(autouse=True)
def _read_the_board_when_it_was_captured(freezer: FrozenDateTimeFactory) -> None:
    """Run all tests in this module at the time when the fixture was recorded.

    The board has clock times with no date ("8:25 AM"). `resolve_time`
    finds the day of each one by comparing it with now. If a time is more
    than `_ROLLOVER_GRACE` (three hours) before now, it moves to tomorrow. If
    the clock is not frozen, that limit moves through the fixture as the real
    clock moves. Between about 11:17 and 11:52 Eastern, it is in the middle
    of this board: the 8:25 train moves to tomorrow, but the 8:52 favorite
    does not. Then `test_picks_the_soonest_favorite_not_the_soonest_train`
    checks that a later train is earlier.

    It failed in CI at 11:35 Eastern after it passed for weeks. This shows
    that a test used the real clock. Tests that need a different time still
    move the clock themselves. This only sets where they start.
    """
    freezer.move_to(RUN_CAPTURED_AT)


def departure(
    train_id: str,
    destination: str = "New York",
    hour: int = 9,
    minute: int = 0,
    line: str = "Morristown Line",
) -> Departure:
    """Return a small departure for filter tests."""
    return Departure(
        train_id=train_id,
        scheduled=at(hour, minute),
        destination=destination,
        line=line,
        line_abbreviation="M&E",
        status=TrainStatus.ON_TIME,
        status_raw="in 5 Min",
    )


class TestUsableDepartures:
    """Which board rows are trains of this commute."""

    def test_includes_trains_only_the_planner_knows(self) -> None:
        """Train 411 is a Gladstone train whose board label is "Summit".

        It connects to a train to New York, so a match by label alone would
        remove it.
        """
        board = DepartureBoard(
            station="Short Hills Station",
            departures=(
                departure("411", destination="Summit"),
                departure("9999", destination="Dover"),
            ),
        )
        route = RouteData(train_ids=frozenset({"411"}))

        usable = usable_departures(board, route, NY_PENN)
        assert [d.train_id for d in usable] == ["411"]

    def test_includes_trains_only_the_label_knows(self) -> None:
        """The planner set can never remove a train. See usable_departures.

        When the set is old or incomplete, a train whose label clearly
        matches must still count. This integration exists to prevent the
        removal of a cancelled train with no message.
        """
        board = DepartureBoard(
            station="Short Hills Station",
            departures=(
                departure("1", destination="New York -SEC"),
                departure("2", destination="Dover"),
            ),
        )
        route = RouteData(complete=False)

        usable = usable_departures(board, route, NY_PENN)
        assert [d.train_id for d in usable] == ["1"]

    def test_label_matching_ignores_the_station_suffix(self) -> None:
        """Official names have a suffix that the board's labels do not have."""
        board = DepartureBoard(
            station="Short Hills Station",
            departures=(departure("1", destination="Hoboken"),),
        )
        usable = usable_departures(board, RouteData(complete=False), "Hoboken Terminal")
        assert len(usable) == 1

    def test_no_destination_means_everything(self) -> None:
        board = DepartureBoard(
            station="Short Hills Station",
            departures=(departure("1"), departure("2", destination="Dover")),
        )
        assert len(usable_departures(board, None, None)) == 2

    def test_no_board_is_empty(self) -> None:
        assert usable_departures(None, None, None) == []


class TestLineResolution:
    """Change board line titles to alert feed codes."""

    @pytest.fixture(name="lines")
    def lines_fixture(self) -> tuple[RailLine, ...]:
        return tuple(
            RailLine(id=row["id"], title=row["title"], abbreviation=row["abbreviation"])
            for row in load_payload("train_lines", "getTrainLines")
        )

    def test_exact_titles_resolve(self, lines: tuple[RailLine, ...]) -> None:
        assert line_code_for_title("Gladstone Branch", lines) == "MNEG"
        assert line_code_for_title("Northeast Corridor", lines) == "NEC"

    def test_the_one_title_that_does_not_match(
        self, lines: tuple[RailLine, ...]
    ) -> None:
        """The board says "Morristown Line"; getTrainLines says "Morris & Essex".

        Twelve of thirteen rail lines match exactly. This is the exception,
        and it is the line that this integration was made for.
        """
        assert line_code_for_title("Morristown Line", lines) == "MNE"

    def test_unknown_titles_do_not_resolve(self, lines: tuple[RailLine, ...]) -> None:
        assert line_code_for_title("Some New Line", lines) is None
        assert line_code_for_title("", lines) is None

    def test_codes_expand_to_the_alert_umbrella(
        self, lines: tuple[RailLine, ...]
    ) -> None:
        """A Gladstone train is covered by MNE alerts."""
        codes = alert_line_codes({"Gladstone Branch"}, lines)
        assert "MNE" in codes

    def test_unresolvable_titles_yield_no_filter(
        self, lines: tuple[RailLine, ...]
    ) -> None:
        """Empty means "do not filter", so all alerts are kept."""
        assert alert_line_codes({"Some New Line"}, lines) == frozenset()


class TestDepartureSensors:
    """Entities with the recorded data."""

    async def test_creates_the_configured_number(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        install_api_mock(aioclient_mock)
        await setup_entry(hass, make_entry(options={CONF_DEPARTURE_COUNT: 2}))

        assert hass.states.get(f"{PREFIX}_next_departure") is not None
        assert hass.states.get(f"{PREFIX}_departure_2") is not None
        assert hass.states.get(f"{PREFIX}_departure_3") is None

    async def test_next_departure_is_a_timestamp(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        install_api_mock(aioclient_mock)
        await setup_entry(hass, make_entry())

        state = hass.states.get(f"{PREFIX}_next_departure")
        assert state is not None
        assert state.attributes["device_class"] == "timestamp"
        assert state.attributes["train_id"]

    async def test_exposes_crowding_by_position(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        install_api_mock(aioclient_mock)
        await setup_entry(hass, make_entry())

        state = hass.states.get(f"{PREFIX}_crowding")
        assert state is not None
        assert state.state in {"light", "moderate", "heavy", "unknown"}

    async def test_no_more_trains_is_unknown_not_unavailable(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """At night, the integration works correctly. There is no train."""
        install_api_mock(
            aioclient_mock,
            {
                "TrainDepartureScreens": {
                    "data": {"getTrainDepartureScreens": {"items": []}}
                }
            },
        )
        await setup_entry(hass, make_entry())

        state = hass.states.get(f"{PREFIX}_next_departure")
        assert state is not None
        assert state.state == "unknown"

    async def test_delay_is_unknown_without_realtime_data(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """Not zero: nothing is known, and that is not "on time"."""
        install_api_mock(
            aioclient_mock,
            {
                "TrainDepartureScreens": {
                    "data": {
                        "getTrainDepartureScreens": {
                            "items": [
                                {
                                    "trainID": "6328",
                                    "departureDate": "11:59 PM",
                                    "destination": "New York",
                                    "line": "Morristown Line",
                                    "lineAbbreviation": "M&E",
                                    "status": "",
                                    "track": "2",
                                    "inlineMessage": "",
                                    "stops": [],
                                    "capacity": None,
                                }
                            ]
                        }
                    }
                }
            },
        )
        await setup_entry(hass, make_entry())

        state = hass.states.get(f"{PREFIX}_delay")
        assert state is not None
        assert state.state == "unknown"


class TestAlertSensors:
    """Alerts for the commute only."""

    async def test_reports_live_incidents(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        install_api_mock(aioclient_mock)
        await setup_entry(hass, make_entry())

        state = hass.states.get(f"{PREFIX}_service_alerts")
        assert state is not None
        assert int(state.state) > 0
        assert state.attributes["messages"]

    async def test_separates_advisories_from_incidents(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """They need different actions, so they are different entities."""
        install_api_mock(aioclient_mock)
        await setup_entry(hass, make_entry())

        alerts = hass.states.get(f"{PREFIX}_service_alerts")
        advisories = hass.states.get(f"{PREFIX}_planned_advisories")
        assert alerts is not None
        assert advisories is not None
        assert set(alerts.attributes["messages"]).isdisjoint(
            advisories.attributes["messages"]
        )

    async def test_scopes_to_this_commutes_lines(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """The data has alerts for five rail lines. Only M&E is ours."""
        install_api_mock(aioclient_mock)
        await setup_entry(hass, make_entry())

        state = hass.states.get(f"{PREFIX}_service_alerts")
        assert state is not None
        assert state.attributes["lines"] == ["MNE"]

    async def test_flags_alerts_naming_our_trains(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """6311 is cancelled on the board and named in the alert feed."""
        install_api_mock(aioclient_mock)
        await setup_entry(hass, make_entry())

        state = hass.states.get(f"{PREFIX}_service_alerts")
        assert state is not None
        assert "6311" in state.attributes["affects_my_trains"]

    async def test_alert_feed_failure_retries_setup(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """Setup needs the alert feed, so if it fails, setup tries again.

        The name says what the test checks. The old name was
        `test_alert_feed_failure_leaves_departures_working`, which said the
        opposite of the behavior. A person who read the test names would think
        that departures continue to work when the alert feed fails. They do
        not, on purpose: this integration exists to compare the two feeds, so
        a board with no alerts is not useful.
        """
        install_api_mock(aioclient_mock, {"SystemStatus": {"data": {}}})
        entry = make_entry()
        entry.add_to_hass(hass)
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        # Setup tries again when the shared status feed cannot load. This is
        # the documented behavior. Check it, not a state between the two.
        assert entry.state.recoverable


@pytest.mark.parametrize("count", [1, 5])
async def test_departure_count_option(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    count: int,
) -> None:
    """The option sets the number of departure sensors."""
    install_api_mock(aioclient_mock)
    await setup_entry(hass, make_entry(options={CONF_DEPARTURE_COUNT: count}))

    created = [
        state
        for state in hass.states.async_all("sensor")
        if "departure" in state.entity_id
    ]
    assert len(created) == count


async def test_attributes_survive_an_empty_board(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """No departures must not raise an error when the attributes are made."""
    install_api_mock(
        aioclient_mock,
        {
            "TrainDepartureScreens": {
                "data": {"getTrainDepartureScreens": {"items": []}}
            }
        },
    )
    await setup_entry(hass, make_entry())

    for suffix in ("next_departure", "delay", "crowding"):
        state = hass.states.get(f"{PREFIX}_{suffix}")
        assert state is not None, suffix
        assert state.state == "unknown"


def test_departure_helper_is_used_consistently() -> None:
    """Check that the test helper stays correct."""
    sample: dict[str, Any] = {"train_id": "1"}
    assert departure(**sample).train_id == "1"


class TestFavorites:
    """The favorite train sensor."""

    async def test_absent_favorites_report_unknown(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """No favorites set does not mean "all trains are favorites"."""
        install_api_mock(aioclient_mock)
        await setup_entry(hass, make_entry())

        state = hass.states.get(f"{PREFIX}_next_favorite")
        assert state is not None
        assert state.state == "unknown"
        assert state.attributes["favorites"] == []

    async def test_picks_the_soonest_favorite_not_the_soonest_train(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """The main purpose: a later train that you take is used."""
        install_api_mock(aioclient_mock)
        await setup_entry(hass, make_entry(options={CONF_FAVORITE_TRAINS: ["6624"]}))

        favorite = hass.states.get(f"{PREFIX}_next_favorite")
        soonest = hass.states.get(f"{PREFIX}_next_departure")
        assert favorite is not None and soonest is not None

        assert favorite.attributes["train_id"] == "6624"
        assert favorite.state != soonest.state
        assert favorite.state > soonest.state

    async def test_case_and_whitespace_are_forgiven(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """You type this into a text box, so accept small differences in format."""
        install_api_mock(aioclient_mock)
        await setup_entry(
            hass, make_entry(options={CONF_FAVORITE_TRAINS: [" 6624 ", ""]})
        )

        state = hass.states.get(f"{PREFIX}_next_favorite")
        assert state is not None
        assert state.attributes["train_id"] == "6624"
        # The empty entry is removed, and does not match all trains.
        assert state.attributes["favorites"] == ["6624"]

    async def test_unmatched_favorite_reports_unknown(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """A weekday train set as a favorite on a weekend must not use the fallback."""
        install_api_mock(aioclient_mock)
        await setup_entry(hass, make_entry(options={CONF_FAVORITE_TRAINS: ["9999"]}))

        state = hass.states.get(f"{PREFIX}_next_favorite")
        assert state is not None
        assert state.state == "unknown"
        assert state.attributes["favorites"] == ["9999"]

    async def test_departure_sensors_flag_favorites(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """Each departure has the flag, not only the favorite."""
        install_api_mock(aioclient_mock)
        await setup_entry(hass, make_entry(options={CONF_FAVORITE_TRAINS: ["6624"]}))

        flags = {}
        for suffix in ("next_departure", "departure_2", "departure_3"):
            state = hass.states.get(f"{PREFIX}_{suffix}")
            assert state is not None
            flags[state.attributes["train_id"]] = state.attributes["favorite"]

        assert flags["6624"] is True
        assert any(value is False for value in flags.values())


class TestProgress:
    """The stops-away sensor, which reads the progress coordinator."""

    @staticmethod
    def _install(hass: HomeAssistant, stops: list[dict[str, Any]] | None) -> None:
        """Put a run (or nothing) in the progress coordinator."""
        entry = hass.config_entries.async_entries(DOMAIN)[0]
        runtime = entry.runtime_data
        runtime.progress.async_set_updated_data(
            None
            if stops is None
            else TrainRun(
                train_id="6320",
                stops=parse_stops(stops, RUN_CAPTURED_AT),
            )
        )

    async def test_reports_stops_away_and_position(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        install_api_mock(aioclient_mock)
        await setup_entry(hass, make_entry())
        self._install(hass, load_payload("stop_list_6320", "getTrainStopList"))
        await hass.async_block_till_done()

        state = hass.states.get(f"{PREFIX}_stops_away")
        assert state is not None
        # This train has passed Short Hills, so there is no count to give.
        assert state.state == "unknown"
        assert state.attributes["last_departed"] == "Millburn"
        assert state.attributes["next_stop"] == "Maplewood"
        assert state.attributes["train_id"] == "6320"
        assert state.attributes["due_at_destination"] is not None

    async def test_reports_an_arrival_estimate_once_aboard(
        self,
        hass: HomeAssistant,
        aioclient_mock: AiohttpClientMocker,
        freezer: FrozenDateTimeFactory,
    ) -> None:
        """After the origin, before the destination: you are on the train.

        The departure board cannot show this period, because it removes a
        train when it leaves. So during the trip, only these attributes give
        data about it.
        """
        install_api_mock(aioclient_mock)
        await setup_entry(hass, make_entry())
        freezer.move_to(RUN_CAPTURED_AT)
        self._install(hass, load_payload("stop_list_6320", "getTrainStopList"))
        await hass.async_block_till_done()

        state = hass.states.get(f"{PREFIX}_stops_away")
        assert state is not None
        assert state.attributes["on_board"] is True
        assert state.attributes["stops_to_destination"] == 5
        assert state.attributes["minutes_late"] == 0
        assert state.attributes["eta_at_destination"] == "2026-08-04T09:12:00-04:00"

    async def test_lateness_is_not_undone_by_passing_the_late_stop(
        self,
        hass: HomeAssistant,
        aioclient_mock: AiohttpClientMocker,
        freezer: FrozenDateTimeFactory,
    ) -> None:
        """When the train arrives at a stop, the proof that it is late is lost.

        You can see that a stop is overdue only before the train gets to it,
        and the stop list has no real times. So when a late stop changes to
        departed, an estimate with no memory goes back to "on time". On the
        22-minute trip from Newark Broad Street to New York Penn, there is no
        stop left that can be overdue. So a train ten minutes late would show
        an arrival on time for all of the last part of the trip.
        """
        install_api_mock(aioclient_mock)
        await setup_entry(hass, make_entry())

        # Eight minutes overdue at Maplewood, and the estimate shows it.
        freezer.move_to(datetime(2026, 8, 4, 8, 40, tzinfo=TZ))
        self._install(hass, load_payload("stop_list_6320", "getTrainStopList"))
        await hass.async_block_till_done()
        overdue = hass.states.get(f"{PREFIX}_stops_away")
        assert overdue is not None
        assert overdue.attributes["minutes_late"] == 8

        # The train passed Maplewood, and the next stop is not due yet.
        stops = load_payload("stop_list_6320", "getTrainStopList")
        for stop in stops[:4]:
            stop["departed"] = True
        self._install(hass, stops)
        await hass.async_block_till_done()

        state = hass.states.get(f"{PREFIX}_stops_away")
        assert state is not None
        assert state.attributes["minutes_late"] == 8, "the delay was forgotten"
        assert state.attributes["eta_at_destination"] == "2026-08-04T09:20:00-04:00"

    async def test_is_not_aboard_while_the_train_is_still_coming(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """If the train has not reached the origin, you are on the platform.

        This has its own test: `on_board` decides whether the Live Activity
        counts down to a departure or to an arrival. If it were reversed, it
        would tell a person who waits at Short Hills that they had arrived.
        """
        install_api_mock(aioclient_mock)
        await setup_entry(hass, make_entry())
        self._install(
            hass,
            [
                {"name": "Summit", "time": "8:20 AM", "departed": True},
                {"name": "Short Hills", "time": "8:31 AM", "departed": False},
                {"name": "New York Penn Station", "time": "9:12 AM", "departed": False},
            ],
        )
        await hass.async_block_till_done()

        state = hass.states.get(f"{PREFIX}_stops_away")
        assert state is not None
        assert state.attributes["on_board"] is False
        assert state.state == "0"

    async def test_unknown_without_a_tracked_train(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """No favorite near enough is not an error, and not zero stops."""
        install_api_mock(aioclient_mock)
        await setup_entry(hass, make_entry())
        self._install(hass, None)
        await hass.async_block_till_done()

        state = hass.states.get(f"{PREFIX}_stops_away")
        assert state is not None
        assert state.state == "unknown"
        assert "last_departed" not in state.attributes

    async def test_counts_stops_when_the_train_is_still_coming(
        self, hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
    ) -> None:
        """Two stops before Short Hills, not after it."""
        install_api_mock(aioclient_mock)
        await setup_entry(hass, make_entry())
        self._install(
            hass,
            [
                {"name": "Summit", "time": "8:20 AM", "departed": True},
                {"name": "Millburn", "time": "8:27 AM", "departed": False},
                {"name": "Short Hills", "time": "8:31 AM", "departed": False},
            ],
        )
        await hass.async_block_till_done()

        state = hass.states.get(f"{PREFIX}_stops_away")
        assert state is not None
        assert state.state == "1"
        assert state.attributes["stops_remaining"] == ["Millburn", "Short Hills"]


async def test_advisories_unit_and_status_availability(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Advisories use the 'advisories' unit and follow the status coordinator's state."""
    install_api_mock(aioclient_mock)
    entry = make_entry()
    await setup_entry(hass, entry)

    alerts = hass.states.get(f"{PREFIX}_service_alerts")
    advisories = hass.states.get(f"{PREFIX}_planned_advisories")
    assert alerts is not None and advisories is not None
    assert alerts.attributes["unit_of_measurement"] == "alerts"
    assert advisories.attributes["unit_of_measurement"] == "advisories"

    aioclient_mock.clear_requests()
    install_api_mock(aioclient_mock, {"SystemStatus": TimeoutError()})
    await entry.runtime_data.status.async_refresh()
    await hass.async_block_till_done()

    alerts_after = hass.states.get(f"{PREFIX}_service_alerts")
    advisories_after = hass.states.get(f"{PREFIX}_planned_advisories")
    assert alerts_after is not None and alerts_after.state == "unavailable"
    assert advisories_after is not None and advisories_after.state == "unavailable"


def test_icons_json_covers_all_entities() -> None:
    """Each entity translation key in strings.json has an MDI icon in icons.json."""
    import json
    from pathlib import Path

    component_dir = Path("custom_components/njtransit")
    strings = json.loads((component_dir / "strings.json").read_text(encoding="utf-8"))
    icons = json.loads((component_dir / "icons.json").read_text(encoding="utf-8"))

    for platform, entities in strings["entity"].items():
        assert platform in icons["entity"], f"missing platform {platform} in icons.json"
        for key in entities:
            entry = icons["entity"][platform].get(key)
            assert isinstance(entry, dict), f"missing {platform}.{key} in icons.json"
            assert entry.get("default", "").startswith("mdi:")
