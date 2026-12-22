"""Checks on the recorded fixtures.

These tests do not test the integration code. They check that the fixtures
still contain the real facts that the design needs. So if someone records a
fixture again to make a test pass, a test here fails.

See AGENTS.md, "Fixtures are evidence".
"""

from __future__ import annotations

import re
from typing import Any

import pytest

from .conftest import load_fixture, load_payload

ALL_FIXTURES = (
    ("system_status_disruption", "getSystemStatus"),
    ("departures_short_hills_disruption", "getTrainDepartureScreens"),
    ("stations_rail_dv", "getTrainScheduleStationsRailForDV"),
    ("train_lines", "getTrainLines"),
    ("trip_planner_short_hills_to_ny", "getTripPlannerSchedule"),
    ("trip_planner_short_hills_to_hoboken", "getTripPlannerSchedule"),
    ("trip_planner_multimodal_short_hills_to_ny", "getTripPlannerSchedule"),
)

# Matches "train 6612" and "train #6607". We use \w and not \d on purpose:
# Trenton's board has Amtrak trains with IDs like "A79".
TRAIN_RE = re.compile(r"\btrain\s+#?(\w{1,5})\b", re.IGNORECASE)


def train_ids(message: str) -> set[str]:
    """Return the train IDs in an alert, but not the trains that it suggests."""
    return set(TRAIN_RE.findall(message.split("Please take")[0]))


def rail_blocks(trips: list[dict[str, Any]]) -> set[str]:
    """Return all commuter rail train IDs in a planner response."""
    return {
        leg["block"]
        for trip in trips
        for leg in trip["legs"]
        if leg["block"] and leg["routeType"] == "C"
    }


@pytest.mark.parametrize(("name", "root_field"), ALL_FIXTURES)
def test_fixture_is_a_successful_response(name: str, root_field: str) -> None:
    """Each fixture parses and has data, not a GraphQL error."""
    payload = load_fixture(name)
    assert "errors" not in payload.get("data", {}), f"{name} recorded an error"
    assert payload["data"][root_field], f"{name} recorded an empty payload"


def test_neither_feed_is_a_superset_of_the_other(
    system_status: list[dict[str, Any]],
    departure_board: dict[str, Any],
) -> None:
    """The fixtures still show the difference that is the reason for this integration.

    Train 6320 was cancelled on the Short Hills board, and the alert feed said
    nothing about it. A REST sensor that reads only the system status does
    not find it.
    """
    alerted: set[str] = set()
    for alert in system_status:
        if alert["abbreviation"] == "MNE" and alert["advisoryAlert"] == "0":
            alerted |= train_ids(alert["message"])

    cancelled = {
        item["trainID"]
        for item in departure_board["items"]
        if "cancel" in item["status"].casefold()
    }

    assert "6320" in cancelled, "the board no longer shows 6320 cancelled"
    assert "6320" not in alerted, "6320 is now in the alert feed; capture is stale"
    assert alerted - cancelled, "alerts no longer name trains absent from the board"


def test_board_status_casing_is_inconsistent(
    departure_board: dict[str, Any],
) -> None:
    """Both "Cancelled" and "CANCELLED" are in one response.

    This is why status normalization ignores case. If NJ Transit makes the
    case the same, we want to know. We do not want to depend on it with no
    test.
    """
    statuses = {
        item["status"]
        for item in departure_board["items"]
        if "cancel" in item["status"].casefold()
    }
    assert len(statuses) > 1, f"casing is now consistent: {statuses}"


def test_capacity_is_partial(departure_board: dict[str, Any]) -> None:
    """Crowding data is only for trains that leave soon, not for the whole board."""
    items = departure_board["items"]
    with_capacity = [item for item in items if item["capacity"]]
    assert with_capacity, "no crowding data captured"
    assert len(with_capacity) < len(items), "capacity is now populated for every row"


def test_board_stops_are_always_empty(departure_board: dict[str, Any]) -> None:
    """The board never fills the stops of a train, but it has the field.

    The site loads them later with getTrainStopList. If this starts to give
    data, we can follow each train with no extra calls, and SPEC §2.2 is
    wrong.
    """
    assert all(not item["stops"] for item in departure_board["items"])


def test_a_single_planner_call_returns_three_trips() -> None:
    """The planner's fixed page size is why RouteCoordinator must page.

    One call gives 4 trains for this pair. The real service day has 51. See
    SPEC §2.6. The spec had this bug before we found it.
    """
    trips = load_payload("trip_planner_short_hills_to_ny", "getTripPlannerSchedule")
    assert len(trips) == 3
    assert len(rail_blocks(trips)) == 4


def test_the_site_default_travel_mode_spends_a_slot_on_a_bus() -> None:
    """Why TRIP_PLANNER_DEFAULTS does not send BCTLXR.

    Recorded with the site's own travelMode. The planner gave train 880 to
    Hoboken, the 126 bus to Port Authority and the subway to Penn Station: 1
    hr 17 min. A direct train left 21 minutes later and arrived 13 minutes
    earlier. Each call gives only three trips (SPEC §2.6), so this trip took
    the place of a useful train. Also, it put 880 on the board, because the
    destination filter used the first rail leg.

    If this fixture contains only rail legs, the endpoint changed. Then check
    the travelMode value again. Do not delete it.
    """
    trips = load_payload(
        "trip_planner_multimodal_short_hills_to_ny", "getTripPlannerSchedule"
    )
    modes = {leg["routeType"] for trip in trips for leg in trip["legs"]}
    assert "B" in modes, "no bus leg -- the recorded multimodal case is gone"
    assert rail_blocks(trips) == {"880"}


def test_commutes_from_one_origin_share_trains() -> None:
    """Two destinations from the same origin can correctly have the same trains.

    Train 411 is a Gladstone train to Summit. You can use it for each commute,
    with a change. It is correct that both entries show it.
    """
    to_ny = rail_blocks(
        load_payload("trip_planner_short_hills_to_ny", "getTripPlannerSchedule")
    )
    to_hoboken = rail_blocks(
        load_payload("trip_planner_short_hills_to_hoboken", "getTripPlannerSchedule")
    )

    assert to_ny & to_hoboken, "the commutes no longer share any train"
    assert to_ny - to_hoboken, "the commutes are no longer distinguishable"
    assert to_hoboken - to_ny, "the commutes are no longer distinguishable"


def test_station_list_covers_the_documented_commute() -> None:
    """The official station list still has the stable penta IDs."""
    stations = load_payload("stations_rail_dv", "getTrainScheduleStationsRailForDV")
    by_title = {station["title"]: station["pentaStationID"] for station in stations}

    assert by_title["Short Hills Station"] == "RT"
    assert by_title["New York Penn Station"] == "NY"
    assert by_title["Hoboken Terminal"] == "HB"


def test_station_titles_are_not_unique() -> None:
    """Penta IDs have more than one title, so the list must remove duplicates.

    Without this, New York Penn is in the config flow three times. See SPEC
    §3.5.
    """
    stations = load_payload("stations_rail_dv", "getTrainScheduleStationsRailForDV")
    penta_ids = {station["pentaStationID"] for station in stations}

    assert len(penta_ids) < len(stations), "aliases are gone; dedupe may be removable"
    aliases = [s["title"] for s in stations if s["pentaStationID"] == "NY"]
    assert len(aliases) > 1, f"NY Penn no longer aliased: {aliases}"


def test_station_titles_do_not_all_share_a_suffix() -> None:
    """You cannot make names by adding " Station"."""
    stations = load_payload("stations_rail_dv", "getTrainScheduleStationsRailForDV")
    unsuffixed = [
        station["title"]
        for station in stations
        if not station["title"].endswith(("Station", "Terminal"))
    ]
    assert unsuffixed, "every title is now suffixed; SPEC 3.5 needs revisiting"


def test_line_umbrella_codes_split_downstream() -> None:
    """MNE in the alert feed is two different line codes.

    Alerts use MNE for both lines. getTrainLines has separate codes for
    Morristown and the Gladstone Branch. The comparison must use both.
    """
    lines = load_payload("train_lines", "getTrainLines")
    abbreviations = {line["abbreviation"] for line in lines}

    assert {"MNE", "MNEG"} <= abbreviations
