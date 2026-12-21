"""Tests for the parsers of API responses.

When possible, the cases come from the recorded disruption data. So they test
real problems in NJ Transit's data (different case, two spaces, `Update:`
prefixes, crowding data for only some trains), not input that we made up.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from custom_components.njtransit.api.models import CrowdLevel, Departure, TrainStatus
from custom_components.njtransit.api.parsing import (
    TZ,
    compute_delay,
    expand_line,
    extract_train_ids,
    parse_alerts,
    parse_board,
    parse_cars,
    parse_countdown,
    parse_crowd_level,
    parse_lines,
    parse_nearby_stations,
    parse_station_coordinates,
    parse_stations,
    parse_status,
    parse_trips,
    resolve_time,
)
from custom_components.njtransit.coordinator import until_next

from .conftest import load_payload

# The time when the disruption fixtures were recorded.
CAPTURED_AT = datetime(2026, 8, 3, 8, 20, tzinfo=TZ)


def at(hour: int, minute: int = 0) -> datetime:
    """Return a local datetime on the recording date."""
    return datetime(2026, 8, 3, hour, minute, tzinfo=TZ)


class TestResolveTime:
    """Clock time strings, with the date from a reference time."""

    def test_resolves_against_the_reference_date(self) -> None:
        assert resolve_time("8:25 AM", at(8, 0)) == at(8, 25)

    def test_tolerates_upstream_double_spacing(self) -> None:
        """Alert text has "the  7:44 AM arrival" with two spaces."""
        assert resolve_time("7:44  AM", at(7, 0)) == at(7, 44)

    def test_rolls_past_midnight(self) -> None:
        """A board fetched at 23:50 listing 12:05 AM means tomorrow."""
        reference = at(23, 50)
        assert resolve_time("12:05 AM", reference) == at(23, 50).replace(
            hour=0, minute=5
        ) + timedelta(days=1)

    def test_keeps_a_recently_departed_train_on_today(self) -> None:
        """Inside the grace period, an earlier time is not tomorrow."""
        assert resolve_time("7:45 AM", at(8, 20)) == at(7, 45)

    @pytest.mark.parametrize("value", ["", "   ", None, "not a time", "25:00 XM"])
    def test_returns_none_for_unusable_input(self, value: str | None) -> None:
        assert resolve_time(value, at(8, 0)) is None

    def test_result_is_timezone_aware(self) -> None:
        resolved = resolve_time("8:25 AM", at(8, 0))
        assert resolved is not None
        assert resolved.tzinfo is not None

    def test_converts_a_foreign_zone_reference(self) -> None:
        """With a UTC reference, the code still uses Eastern clock time."""
        reference = datetime(2026, 8, 3, 12, 0, tzinfo=ZoneInfo("UTC"))  # 08:00 ET
        assert resolve_time("8:25 AM", reference) == at(8, 25)

    def test_spring_forward_gap(self) -> None:
        """2:30 AM does not exist on the spring transition; do not crash."""
        reference = datetime(2026, 3, 8, 1, 0, tzinfo=TZ)
        assert resolve_time("2:30 AM", reference) is not None

    def test_fall_back_ambiguity_resolves_to_the_first_occurrence(self) -> None:
        """1:30 AM occurs two times. Use the earlier, safer one."""
        reference = datetime(2026, 11, 1, 0, 30, tzinfo=TZ)
        resolved = resolve_time("1:30 AM", reference)
        assert resolved is not None
        assert resolved.fold == 0


class TestStatus:
    """Board status normalization."""

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("Cancelled", TrainStatus.CANCELLED),
            ("CANCELLED", TrainStatus.CANCELLED),
            ("cancelled", TrainStatus.CANCELLED),
            ("in 21 Min", TrainStatus.ON_TIME),
            ("in 4 Min", TrainStatus.ON_TIME),
            ("BOARDING", TrainStatus.BOARDING),
            # The stop list writes it with no space. The board does not.
            ("OnTime", TrainStatus.ON_TIME),
            ("ALL ABOARD", TrainStatus.ALL_ABOARD),
            ("Late", TrainStatus.DELAYED),
            ("Delayed", TrainStatus.DELAYED),
            ("", TrainStatus.UNKNOWN),
            (None, TrainStatus.UNKNOWN),
            ("Something New Upstream", TrainStatus.UNKNOWN),
        ],
    )
    def test_normalizes(self, raw: str | None, expected: TrainStatus) -> None:
        assert parse_status(raw) == expected

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [("in 21 Min", 21), ("in 4 min", 4), ("", None), (None, None), ("Late", None)],
    )
    def test_countdown(self, raw: str | None, expected: int | None) -> None:
        assert parse_countdown(raw) == expected


class TestComputeDelay:
    """Delay calculated from the countdown and the scheduled time."""

    def test_late_train(self) -> None:
        """Scheduled 8:25, a countdown of 21 minutes at 8:20 -> 16 late."""
        assert compute_delay("in 21 Min", at(8, 25), at(8, 20)) == 16

    def test_on_time_train_is_zero(self) -> None:
        assert compute_delay("in 5 Min", at(8, 25), at(8, 20)) == 0

    def test_early_is_clamped(self) -> None:
        """Trains do not leave early. Never report a negative delay."""
        assert compute_delay("in 1 Min", at(8, 25), at(8, 20)) == 0

    def test_no_realtime_data_is_none_not_zero(self) -> None:
        """An empty status means "unknown", which is not "on time"."""
        assert compute_delay("", at(8, 25), at(8, 20)) is None

    def test_missing_schedule_is_none(self) -> None:
        assert compute_delay("in 5 Min", None, at(8, 20)) is None


class TestExtractTrainIds:
    """Train numbers found in alert text."""

    def test_bare_and_hashed_forms(self) -> None:
        message = "M and E train 6612 is late; M and E train #6607 is later"
        assert extract_train_ids(message) == {"6612", "6607"}

    def test_ignores_suggested_substitutes(self) -> None:
        """The suggested train tells you what to do. It has no problem."""
        message = (
            "M and E train #6324, the 8:54 AM departure from Summit, is cancelled. "
            "Please take train #7877, the 9:14 PM departure from PSNY."
        )
        assert extract_train_ids(message) == {"6324"}

    def test_handles_non_numeric_ids(self) -> None:
        """Trenton's board has Amtrak trains like A79."""
        assert extract_train_ids("Amtrak train A79 is delayed") == {"A79"}

    def test_upper_cases_what_the_prose_wrote(self) -> None:
        """The pattern ignores case. `findall` does not.

        All callers compare these with a board train ID. When the function
        returned the case from the alert text, an alert about `a624` did not
        match the board's `A624`, and there was no error.
        """
        assert extract_train_ids("train a624 is late") == {"A624"}

    @pytest.mark.parametrize("message", ["", None, "Track work this weekend"])
    def test_line_level_alerts_name_no_train(self, message: str | None) -> None:
        assert extract_train_ids(message) == frozenset()

    def test_matches_the_real_disruption_feed(
        self, system_status: list[dict[str, Any]]
    ) -> None:
        """With the recorded data, the result is exactly the expected set."""
        found: set[str] = set()
        for alert in system_status:
            if alert["abbreviation"] == "MNE" and alert["advisoryAlert"] == "0":
                found |= extract_train_ids(alert["message"])
        assert found == {"309", "6311", "6324", "6607"}


class TestExpandLine:
    """Line codes that include more than one line."""

    @pytest.mark.parametrize(
        ("code", "expected"),
        [
            ("MNE", {"MNE", "MNEG"}),
            ("BNTN", {"BNTN", "BNTNM"}),
            ("NEC", {"NEC"}),
            ("SOMETHINGNEW", {"SOMETHINGNEW"}),
        ],
    )
    def test_expands(self, code: str, expected: set[str]) -> None:
        assert expand_line(code) == expected


class TestCrowding:
    """Decode the color of each car."""

    @pytest.mark.parametrize(
        ("color", "expected"),
        [
            ("#0B6623", CrowdLevel.LIGHT),
            ("#0b6623", CrowdLevel.LIGHT),
            ("#FFD300", CrowdLevel.MODERATE),
            ("#123456", CrowdLevel.UNKNOWN),
            ("", CrowdLevel.UNKNOWN),
            (None, CrowdLevel.UNKNOWN),
        ],
    )
    def test_decodes(self, color: str | None, expected: CrowdLevel) -> None:
        assert parse_crowd_level(color) == expected

    def test_absent_capacity_is_empty_not_an_error(self) -> None:
        assert parse_cars(None) == ()
        assert parse_cars({}) == ()

    def test_flattens_sections_keeping_position(self) -> None:
        cars = parse_cars(
            {
                "sections": [
                    {
                        "position": "Front",
                        "cars": [{"color": "#0B6623", "number": "1"}],
                    },
                    {"position": "Back", "cars": [{"color": "#FFD300", "number": "2"}]},
                ]
            }
        )
        assert [(car.number, car.position, car.level) for car in cars] == [
            ("1", "Front", CrowdLevel.LIGHT),
            ("2", "Back", CrowdLevel.MODERATE),
        ]


class TestParseBoard:
    """The departure board, with the recorded data."""

    def test_parses_every_usable_row(self, departure_board: dict[str, Any]) -> None:
        board = parse_board("Short Hills Station", departure_board, CAPTURED_AT)
        assert len(board.departures) == len(departure_board["items"])

    def test_normalizes_mixed_casing_cancellations(
        self, departure_board: dict[str, Any]
    ) -> None:
        """6320 and 6311 are cancelled, with different case in NJ Transit's data."""
        board = parse_board("Short Hills Station", departure_board, CAPTURED_AT)
        cancelled = {
            departure.train_id
            for departure in board.departures
            if departure.status is TrainStatus.CANCELLED
        }
        assert {"6320", "6311"} <= cancelled

    def test_preserves_raw_status(self, departure_board: dict[str, Any]) -> None:
        board = parse_board("Short Hills Station", departure_board, CAPTURED_AT)
        by_id = {departure.train_id: departure for departure in board.departures}
        assert by_id["6320"].status_raw == "Cancelled"
        assert by_id["6311"].status_raw == "CANCELLED"

    @pytest.mark.parametrize(
        ("status", "delay", "expected"),
        [
            # Cancelled always has priority. The delay is None for a cancelled
            # train, so if the code read the delay first, it would show nothing.
            (TrainStatus.CANCELLED, None, "Cancelled"),
            (TrainStatus.CANCELLED, 12, "Cancelled"),
            # The number of minutes late has priority over the enum, which cannot show it.
            (TrainStatus.DELAYED, 22, "22 min late"),
            (TrainStatus.BOARDING, 5, "5 min late"),
            (TrainStatus.BOARDING, None, "Boarding"),
            (TrainStatus.ALL_ABOARD, 0, "All aboard"),
            (TrainStatus.DEPARTED, 0, "Departed"),
            (TrainStatus.ON_TIME, 0, "On time"),
            # No realtime data yet is not the same as on time.
            (TrainStatus.ON_TIME, None, ""),
            (TrainStatus.UNKNOWN, None, ""),
        ],
    )
    def test_status_text_combines_status_and_delay(
        self, status: TrainStatus, delay: int | None, expected: str
    ) -> None:
        """One phrase from two fields. Neither field is enough alone.

        Before, each caller combined these fields itself. The kiosk board did
        it with column indexes. That looked like a display problem, but it
        was a correctness problem.
        """
        departure = Departure(
            train_id="6320",
            scheduled=CAPTURED_AT,
            destination="New York",
            line="Morristown Line",
            line_abbreviation="M&E",
            status=status,
            status_raw="",
            delay_minutes=delay,
        )
        assert departure.status_text == expected

    def test_status_text_on_the_recorded_disruption(
        self, departure_board: dict[str, Any]
    ) -> None:
        """The cancelled trains show it, and the unknown trains show nothing."""
        board = parse_board("Short Hills Station", departure_board, CAPTURED_AT)
        by_id = {departure.train_id: departure for departure in board.departures}
        assert by_id["6320"].status_text == "Cancelled"
        assert by_id["6311"].status_text == "Cancelled"
        assert all(d.status_text == "" for d in board.departures if not d.status_raw)

    def test_crowding_is_partial(self, departure_board: dict[str, Any]) -> None:
        board = parse_board("Short Hills Station", departure_board, CAPTURED_AT)
        with_cars = [d for d in board.departures if d.cars]
        assert 0 < len(with_cars) < len(board.departures)

    def test_departures_without_realtime_have_no_delay(
        self, departure_board: dict[str, Any]
    ) -> None:
        board = parse_board("Short Hills Station", departure_board, CAPTURED_AT)
        no_status = [d for d in board.departures if not d.status_raw]
        assert no_status, "capture no longer has rows lacking realtime data"
        assert all(d.delay_minutes is None for d in no_status)

    def test_skips_rows_without_a_train_id(self) -> None:
        board = parse_board(
            "Nowhere",
            {"items": [{"trainID": "", "departureDate": "8:25 AM"}]},
            CAPTURED_AT,
        )
        assert board.departures == ()

    def test_empty_payload_is_an_empty_board(self) -> None:
        board = parse_board("Nowhere", None, CAPTURED_AT)
        assert board.departures == ()
        assert board.banner_message is None


class TestParseAlerts:
    """The system status feed, with the recorded data."""

    def test_splits_live_incidents_from_advisories(
        self, system_status: list[dict[str, Any]]
    ) -> None:
        alerts = parse_alerts(system_status)
        mne = [a for a in alerts if a.line_abbreviation == "MNE"]
        assert [a for a in mne if not a.is_advisory]
        assert [a for a in mne if a.is_advisory]

    def test_empty_payload(self) -> None:
        assert parse_alerts(None) == ()


class TestParseTrips:
    """Trip planner trips."""

    def test_extracts_rail_trains_in_order(self) -> None:
        trips = parse_trips(
            load_payload("trip_planner_short_hills_to_ny", "getTripPlannerSchedule"),
            CAPTURED_AT,
        )
        assert trips
        assert all(trip.train_id == trip.train_ids[0] for trip in trips)

    def test_identifies_transfers(self) -> None:
        """The Gladstone-to-Summit trip needs a change of train."""
        trips = parse_trips(
            load_payload("trip_planner_short_hills_to_ny", "getTripPlannerSchedule"),
            CAPTURED_AT,
        )
        assert any(trip.has_transfer for trip in trips)

    def test_skips_the_null_block_sentinel_leg(self) -> None:
        """The planner adds a leg with no block at the end. It is not a train."""
        trips = parse_trips(
            load_payload("trip_planner_short_hills_to_ny", "getTripPlannerSchedule"),
            CAPTURED_AT,
        )
        assert all("" not in trip.train_ids for trip in trips)
        assert all(all(trip.train_ids) for trip in trips)

    def test_excludes_path_legs(self) -> None:
        """PATH blocks use different IDs, and must not be used as trains."""
        trips = parse_trips(
            load_payload(
                "trip_planner_short_hills_to_hoboken", "getTripPlannerSchedule"
            ),
            CAPTURED_AT,
        )
        assert all("114992" not in trip.train_ids for trip in trips)

    def test_arrival_is_the_end_of_the_itinerary_not_the_last_train(self) -> None:
        """A trip with more than one mode continues after its last rail leg.

        Train 880 arrives at Hoboken at 6:45 PM. The trip continues by bus and
        subway, and arrives at Penn Station at 7:27 PM. When the code read the
        arrival of the rail leg, it showed a 35-minute trip to New York. That
        was wrong, and it looked like the best train on the board.
        """
        trips = parse_trips(
            load_payload(
                "trip_planner_multimodal_short_hills_to_ny", "getTripPlannerSchedule"
            ),
            at(17, 43),
        )
        assert len(trips) == 1
        trip = trips[0]

        assert trip.train_ids == ("880",)
        assert trip.departure.strftime("%I:%M %p").lstrip("0") == "6:10 PM"
        assert trip.arrival.strftime("%I:%M %p").lstrip("0") == "7:27 PM"
        assert (trip.arrival - trip.departure).total_seconds() / 60 == 77

    def test_arrival_after_departure_across_midnight(self) -> None:
        """A trip that goes past midnight must not arrive before it leaves."""
        trips = parse_trips(
            [
                {
                    "duration": "45 min",
                    "legs": [
                        {
                            "block": "999",
                            "routeType": "C",
                            "onStopTime": "11:45 PM",
                            "offStopTime": "12:30 AM",
                        }
                    ],
                }
            ],
            at(23, 0),
        )
        assert len(trips) == 1
        assert trips[0].arrival > trips[0].departure

    def test_ignores_itineraries_with_no_rail_leg(self) -> None:
        trips = parse_trips(
            [{"duration": "10 min", "legs": [{"routeType": "W", "block": None}]}],
            CAPTURED_AT,
        )
        assert trips == ()


class TestParseStations:
    """The official station list."""

    def test_keeps_alias_rows(self) -> None:
        """The caller removes duplicates, not the parser."""
        stations = parse_stations(
            load_payload("stations_rail_dv", "getTrainScheduleStationsRailForDV")
        )
        ny_aliases = [s for s in stations if s.penta_id == "NY"]
        assert len(ny_aliases) > 1

    def test_skips_rows_missing_an_identifier(self) -> None:
        stations = parse_stations(
            [
                {"title": "Real Station", "pentaStationID": "RS"},
                {"title": "", "pentaStationID": "XX"},
                {"title": "No ID", "pentaStationID": ""},
            ]
        )
        assert [station.penta_id for station in stations] == ["RS"]


class TestParseLines:
    """The rail line list."""

    def test_parses_the_capture(self) -> None:
        lines = parse_lines(load_payload("train_lines", "getTrainLines"))
        abbreviations = {line.abbreviation for line in lines}
        assert {"MNE", "MNEG", "NEC"} <= abbreviations

    def test_skips_rows_without_an_abbreviation(self) -> None:
        assert parse_lines([{"id": "x", "title": "y", "abbreviation": ""}]) == ()


class TestNearbyStations:
    """Nearby station results, which are not sorted and are in feet."""

    def test_sorts_by_distance(self) -> None:
        """NJ Transit does not sort them.

        The data was recorded *at* Short Hills, and it lists Millburn first.
        So a parser that used that order would suggest the wrong station to a
        person who is on the correct platform.
        """
        stations = parse_nearby_stations(
            load_payload(
                "nearest_stations_short_hills",
                "getTrainScheduleStationsRailForDVClose",
            )
        )
        assert stations[0].penta_id == "RT"
        assert [station.metres for station in stations] == sorted(
            station.metres for station in stations
        )

    def test_converts_feet_to_metres(self) -> None:
        """One row, one meter away, recorded at the station."""
        stations = parse_nearby_stations(
            [{"title": "Short Hills", "pentaStationID": "RT", "distance": "5280"}]
        )
        assert stations[0].metres == pytest.approx(1609.34, abs=0.1)

    @pytest.mark.parametrize(
        "row",
        [
            {"title": "Short Hills", "pentaStationID": "RT"},
            {"title": "Short Hills", "pentaStationID": "RT", "distance": None},
            {"title": "Short Hills", "pentaStationID": "RT", "distance": "soon"},
            {"title": "", "pentaStationID": "RT", "distance": "10"},
        ],
        ids=["missing", "null", "unparseable", "no title"],
    )
    def test_drops_rows_that_cannot_be_ranked(self, row: dict[str, Any]) -> None:
        """We ask only to sort by distance, so a row with no distance is useless.

        If the distance were zero by default, the row would be first, and it
        would be the suggestion.
        """
        assert parse_nearby_stations([row]) == ()


class TestStationCoordinates:
    """The position of a station, from an operation that gives an answer also when it has none."""

    def test_returns_the_exact_title(self) -> None:
        coordinates = parse_station_coordinates(
            load_payload("station_coordinates_short_hills", "getTripPlannerAlternates"),
            "Short Hills Station",
        )
        assert coordinates is not None
        assert coordinates[0] == pytest.approx(40.725249)
        assert coordinates[1] == pytest.approx(-74.323751)

    def test_an_unknown_title_is_none_not_the_nearest_row(self) -> None:
        """The dangerous case, and the reason that this is not `rows[0]`.

        For a title that it does not know, NJ Transit still gives an answer,
        with real stations that are miles away. For Secaucus Junction Lower
        Level, it gives Hoboken Terminal and Lincoln Harbor. If we used the
        first row, we would put a station in the wrong town, with no warning.
        """
        payload = load_payload(
            "station_coordinates_short_hills", "getTripPlannerAlternates"
        )
        assert (
            parse_station_coordinates(payload, "Secaucus Junction Lower Level") is None
        )

    def test_a_matching_row_without_usable_numbers_is_none(self) -> None:
        assert (
            parse_station_coordinates(
                [{"title": "Short Hills Station", "latitude": "", "longitude": ""}],
                "Short Hills Station",
            )
            is None
        )

    def test_no_payload_is_none(self) -> None:
        assert parse_station_coordinates(None, "Short Hills Station") is None


class TestDSTArithmetic:
    """Time calculations across America/New_York DST changes."""

    def test_compute_delay_across_spring_forward(self) -> None:
        """2:00 AM EST changes to 3:00 AM EDT on 2026-03-08."""
        reference = datetime(2026, 3, 8, 1, 50, tzinfo=TZ)
        scheduled = datetime(2026, 3, 8, 3, 10, tzinfo=TZ)
        # 20 real minutes until scheduled; "in 25 Min" is 5 minutes late.
        assert compute_delay("in 25 Min", scheduled, reference) == 5

    def test_compute_delay_across_fall_back(self) -> None:
        """2:00 AM EDT changes back to 1:00 AM EST on 2026-11-01."""
        reference = datetime(2026, 11, 1, 1, 50, tzinfo=TZ, fold=0)
        scheduled = datetime(2026, 11, 1, 2, 10, tzinfo=TZ)
        # 80 real minutes until scheduled; "in 85 Min" is 5 minutes late.
        assert compute_delay("in 85 Min", scheduled, reference) == 5

    def test_resolve_time_uses_fold_zero_during_fall_back(self) -> None:
        """Clock times that occur two times in the fall use fold=0, also from fold=1."""
        reference = datetime(2026, 11, 1, 1, 30, tzinfo=TZ, fold=1)
        resolved = resolve_time("1:45 AM", reference)
        assert resolved is not None
        assert resolved.fold == 0

    def test_until_next_across_spring_forward_and_fall_back(self) -> None:
        """The daily schedule wait uses real UTC hours across DST changes."""
        spring = datetime(2026, 3, 8, 1, 45, tzinfo=TZ)
        assert until_next(time(1, 45), spring) == timedelta(hours=23)

        fall = datetime(2026, 11, 1, 1, 45, tzinfo=TZ, fold=0)
        assert until_next(time(1, 45), fall) == timedelta(hours=25)
