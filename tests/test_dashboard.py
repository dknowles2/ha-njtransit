"""The example dashboard's templates, rendered with real states.

You cannot load and run a Lovelace dashboard in a test, as you can with a
blueprint. So the tests take the cards from the YAML and render them with Home
Assistant's template engine. That is enough: these cards only render data, and
all their bugs were rendering bugs. Examples: a large countdown to a cancelled
train, a pill joined to the end of a heading, and an overdue track at a
station that shows no tracks.

The tests find cards by text in their content, not by position. So if the
order of the dashboard changes, a test cannot test a different card with no
error.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.template import Template

from custom_components.njtransit.api.parsing import TZ
from custom_components.njtransit.event import TRACK_OVERDUE_LEAD

DASHBOARD = Path(__file__).resolve().parent.parent / "dashboards" / "trains.yaml"

MORNING_PREFIX = "short_hills_station_to_new_york_penn_station"
EVENING_PREFIX = "new_york_penn_station_to_short_hills_station"

PREFIX = f"sensor.{MORNING_PREFIX}"
FAVORITE = f"{PREFIX}_next_favorite"
ROWS = [f"{PREFIX}_next_departure", f"{PREFIX}_departure_2", f"{PREFIX}_departure_3"]
DISRUPTED = f"binary_sensor.{MORNING_PREFIX}_commute_disrupted"

NOW = datetime(2026, 8, 5, 8, 0, tzinfo=TZ)


def views() -> list[dict[str, Any]]:
    """Return the dashboard's views."""
    return yaml.safe_load(DASHBOARD.read_text())["views"]


def card(signature: str, view: int = 0) -> str:
    """Return the markdown card whose template contains ``signature``."""
    contents = [
        c["content"]
        for c in views()[view]["sections"][0]["cards"]
        if c["type"] == "markdown" and signature in c["content"]
    ]
    assert len(contents) == 1, f"{signature!r} matched {len(contents)} cards, want 1"
    return contents[0]


HERO = "Nothing on the board"
TABLE = "| Departs | Train | Trk | |"
NOTICES = "affects_my_trains"


def render(hass: HomeAssistant, content: str) -> str:
    """Render one card the way Home Assistant renders it."""
    return str(Template(content, hass).async_render(parse_result=False))


def departure(
    hass: HomeAssistant,
    entity: str,
    *,
    minutes: int | None,
    train_id: str = "6320",
    track: str | None = "4",
    signaled_track: str | None = None,
    status: str = "on_time",
    status_text: str = "On time",
    delay: int | None = 0,
    crowding: str = "unknown",
    cars: list[dict[str, str]] | None = None,
    favorites: list[str] | None = None,
) -> None:
    """Set the state of one departure sensor."""
    when = (
        (NOW + timedelta(minutes=minutes)).isoformat()
        if minutes is not None
        else "unknown"
    )
    hass.states.async_set(
        entity,
        when,
        {
            "train_id": train_id,
            "track": track,
            "signaled_track": signaled_track,
            "status": status,
            "status_text": status_text,
            "delay_minutes": delay,
            "destination": "New York",
            "crowding": crowding,
            "cars": cars or [],
            "alerts": [],
            "favorites": favorites if favorites is not None else ["6320"],
        },
    )


@pytest.fixture(autouse=True)
def at_eight(freezer: FrozenDateTimeFactory) -> None:
    """Freeze the clock, because each countdown on this dashboard uses now."""
    freezer.move_to(NOW)


class TestTheHeroNeverCountsDownToSomethingUncatchable:
    """The bug that users saw during a line suspension."""

    async def test_a_wholly_cancelled_board_says_so(self, hass: HomeAssistant) -> None:
        """A large "7 MIN" for a train that did not run.

        A cancelled train stays on the board, so that you can see it. So when
        the fallback used the first row, the largest text on the page was for
        a train that nobody could take, with the word Cancelled under it in
        very small text.
        """
        for index, entity in enumerate(ROWS):
            departure(
                hass,
                entity,
                minutes=12 + index * 60,
                train_id=f"69{index}",
                status="cancelled",
                status_text="Cancelled",
                delay=None,
            )
        departure(hass, FAVORITE, minutes=None)

        output = render(hass, card(HERO))

        assert "Every upcoming departure is cancelled" in output
        # `*min*` is the unit of the countdown. If it is not there, there is no
        # countdown. That is what this test checks.
        assert "*min*" not in output

    async def test_the_fallback_skips_to_a_boardable_train(
        self, hass: HomeAssistant
    ) -> None:
        """One cancellation is not a suspension."""
        departure(
            hass,
            ROWS[0],
            minutes=12,
            train_id="6918",
            status="cancelled",
            status_text="Cancelled",
            delay=None,
        )
        departure(hass, ROWS[1], minutes=20, train_id="6920")
        departure(hass, ROWS[2], minutes=80, train_id="6922")
        departure(hass, FAVORITE, minutes=None)

        output = render(hass, card(HERO))

        assert "6920" in output
        assert "20 *min*" in output

    async def test_a_cancelled_favourite_is_still_shown(
        self, hass: HomeAssistant
    ) -> None:
        """The filter selects the fallback train. It does not hide news.

        If the train that you planned to take does not run, that is the most
        important thing that this card can tell you.
        """
        departure(hass, ROWS[0], minutes=20, train_id="6920")
        departure(
            hass,
            FAVORITE,
            minutes=12,
            train_id="6320",
            status="cancelled",
            status_text="Cancelled",
            delay=None,
        )

        output = render(hass, card(HERO))

        assert "6320" in output
        assert "**`Cancelled`**" in output


class TestTheTrackPill:
    """Four states, and the state that must not show at the wrong station."""

    async def test_an_assigned_track_is_the_neutral_pill(
        self, hass: HomeAssistant
    ) -> None:
        departure(hass, ROWS[0], minutes=12, track="4")
        departure(hass, FAVORITE, minutes=12, track="4")

        assert "`Track 4`" in render(hass, card(HERO))

    async def test_a_missing_track_inside_the_threshold_is_overdue(
        self, hass: HomeAssistant
    ) -> None:
        """This has a meaning only because the other rows have tracks."""
        departure(hass, ROWS[0], minutes=4, track=None)
        departure(hass, ROWS[1], minutes=40, track="7")
        departure(hass, FAVORITE, minutes=4, track=None)

        assert "Track overdue" in render(hass, card(HERO))

    async def test_a_station_posting_no_tracks_makes_no_claim(
        self, hass: HomeAssistant
    ) -> None:
        """The same check that the integration uses before it fires `track_overdue`.

        Without it, at a station that never shows tracks (or with a feed that
        removes the field), all trains would always be overdue. That is a very
        noisy way to say nothing.
        """
        for entity in ROWS:
            departure(hass, entity, minutes=4, track=None)
        departure(hass, FAVORITE, minutes=4, track=None)

        output = render(hass, card(HERO))

        assert "Track overdue" not in output
        assert "Track not posted" in output

    async def test_a_track_still_due_is_not_yet_a_deviation(
        self, hass: HomeAssistant
    ) -> None:
        departure(hass, ROWS[0], minutes=20, track=None)
        departure(hass, ROWS[1], minutes=40, track="7")
        departure(hass, FAVORITE, minutes=20, track=None)

        output = render(hass, card(HERO))

        assert "Track overdue" not in output
        assert "Track due" in output

    def test_the_overdue_threshold_matches_the_integration(self) -> None:
        """A card that does not agree with its event is worse than no card and no event.

        `TRACK_OVERDUE_LEAD` has changed one time already. Only this test
        connects these two numbers.
        """
        minutes = int(TRACK_OVERDUE_LEAD.total_seconds() // 60)
        assert f"mins <= {minutes} %}}**`⚠️ Track overdue`**" in card(HERO)

    async def test_a_cancelled_train_suppresses_track_and_overdue_pills(
        self, hass: HomeAssistant
    ) -> None:
        """Cancelled trains never get a track, and must not show Track overdue."""
        departure(hass, ROWS[0], minutes=4, track="7")
        departure(
            hass,
            FAVORITE,
            minutes=4,
            track=None,
            signaled_track="3",
            status="cancelled",
            status_text="Cancelled",
            delay=None,
        )

        output = render(hass, card(HERO))

        assert "**`Cancelled`**" in output
        assert "Track overdue" not in output
        assert "Track not posted" not in output
        assert "Track 3 (likely)" not in output

    async def test_a_signaled_track_shows_as_likely(self, hass: HomeAssistant) -> None:
        """Before the board shows a track, the card shows the RailData signal track."""
        departure(hass, ROWS[0], minutes=12, track=None, signaled_track="3")
        departure(hass, FAVORITE, minutes=12, track=None, signaled_track="3")

        assert "`Track 3 (likely)`" in render(hass, card(HERO))

    async def test_stops_away_is_singular_for_one_stop(
        self, hass: HomeAssistant
    ) -> None:
        """'1 stop away', not '1 stops away'."""
        departure(hass, ROWS[0], minutes=12, track="4")
        departure(hass, FAVORITE, minutes=12, track="4")
        hass.states.async_set(f"{PREFIX}_stops_away", "1", {"next_stop": "Summit"})

        output = render(hass, card(HERO))
        assert "**1** stop away" in output
        assert "stops away" not in output

        hass.states.async_set(f"{PREFIX}_stops_away", "2", {"next_stop": "Chatham"})
        assert "**2** stops away" in render(hass, card(HERO))


class TestCrowding:
    """Where to stand, and only when another place would be better."""

    async def test_it_names_the_emptier_end(self, hass: HomeAssistant) -> None:
        cars = [
            {"number": "1", "position": "Front", "crowding": "heavy"},
            {"number": "2", "position": "Back", "crowding": "light"},
        ]
        departure(hass, ROWS[0], minutes=12, cars=cars)
        departure(hass, FAVORITE, minutes=12, cars=cars)

        assert "Back cars are emptier" in render(hass, card(HERO))

    async def test_a_uniformly_full_train_says_nothing(
        self, hass: HomeAssistant
    ) -> None:
        """ "Front busy, middle busy, back busy" gives three facts and no decision."""
        cars = [
            {"number": "1", "position": "Front", "crowding": "heavy"},
            {"number": "2", "position": "Back", "crowding": "heavy"},
        ]
        departure(hass, ROWS[0], minutes=12, cars=cars)
        departure(hass, FAVORITE, minutes=12, cars=cars)

        assert "emptier" not in render(hass, card(HERO))


class TestTheDeparturesTable:
    """Aligned columns, which make three departures easy to read quickly."""

    async def test_each_row_carries_its_track(self, hass: HomeAssistant) -> None:
        departure(hass, ROWS[0], minutes=12, train_id="6320", track="4")
        departure(hass, ROWS[1], minutes=60, train_id="6322", track="7")
        departure(hass, ROWS[2], minutes=None)

        output = render(hass, card(TABLE))

        assert "| 6320 | `4` |" in output
        assert "| 6322 | `7` |" in output

    async def test_a_missing_track_inside_the_threshold_is_flagged(
        self, hass: HomeAssistant
    ) -> None:
        departure(hass, ROWS[0], minutes=4, train_id="6320", track=None)
        departure(hass, ROWS[1], minutes=60, train_id="6322", track="7")
        departure(hass, ROWS[2], minutes=None)

        assert "**`⚠️`**" in render(hass, card(TABLE))

    async def test_an_empty_board_is_stated_rather_than_left_blank(
        self, hass: HomeAssistant
    ) -> None:
        for entity in ROWS:
            departure(hass, entity, minutes=None)

        assert "Nothing scheduled" in render(hass, card(TABLE))

    async def test_a_cancelled_row_is_not_flagged_overdue_or_signaled(
        self, hass: HomeAssistant
    ) -> None:
        departure(
            hass,
            ROWS[0],
            minutes=4,
            train_id="6320",
            track=None,
            signaled_track="3",
            status="cancelled",
            status_text="Cancelled",
            delay=None,
        )
        departure(hass, ROWS[1], minutes=60, train_id="6322", track="7")
        departure(hass, ROWS[2], minutes=None)

        output = render(hass, card(TABLE))

        assert "| 6320 | *`—`* | **`Cancelled`** |" in output
        assert "⚠️" not in output
        assert "3?" not in output

    async def test_a_signaled_track_shows_with_question_mark(
        self, hass: HomeAssistant
    ) -> None:
        departure(
            hass,
            ROWS[0],
            minutes=12,
            train_id="6320",
            track=None,
            signaled_track="3",
        )
        departure(hass, ROWS[1], minutes=None)
        departure(hass, ROWS[2], minutes=None)

        assert "| 6320 | `3?` |" in render(hass, card(TABLE))

    async def test_a_past_departure_shows_departed_instead_of_now(
        self, hass: HomeAssistant
    ) -> None:
        departure(hass, ROWS[0], minutes=-3, train_id="6320", track="4")
        departure(hass, ROWS[1], minutes=0, train_id="6322", track="7")
        departure(hass, ROWS[2], minutes=None)

        output = render(hass, card(TABLE))

        assert "*departed* | 6320 |" in output
        assert "*now* | 6322 |" in output


class TestServiceNotices:
    """Three paragraphs about another line and one about your train."""

    async def test_it_leads_with_whether_a_notice_names_your_train(
        self, hass: HomeAssistant
    ) -> None:
        hass.states.async_set(
            f"{PREFIX}_service_alerts",
            "1",
            {
                "messages": ["Train 6320 is cancelled due to a disabled train"],
                "affects_my_trains": ["6320"],
            },
        )
        hass.states.async_set(f"{PREFIX}_planned_advisories", "0", {"messages": []})

        output = render(hass, card(NOTICES))

        assert "Names your train 6320" in output

    async def test_line_level_noise_is_not_dressed_up_as_yours(
        self, hass: HomeAssistant
    ) -> None:
        hass.states.async_set(
            f"{PREFIX}_service_alerts",
            "1",
            {
                "messages": ["Gladstone Branch is operating close to schedule"],
                "affects_my_trains": [],
            },
        )
        hass.states.async_set(f"{PREFIX}_planned_advisories", "0", {"messages": []})

        output = render(hass, card(NOTICES))

        assert "Names your train" not in output
        assert "Gladstone" in output


class TestTheTwoViewsStayInStep:
    """Morning and evening are the same cards with one different string."""

    def test_they_are_identical_apart_from_the_commute(self) -> None:
        """Each fix must go into both, and only this test makes sure of it.

        Each card sets the prefix on its first line so that this is true.
        Without the test, nobody sees a fix that is in one view but not in the
        other, until someone reads the wrong direction of their commute.
        """
        _, morning, evening = views()

        def normalise(view: dict[str, Any], prefix: str, route: str, icon: str) -> str:
            # `allow_unicode` is necessary. If not, the arrow in each heading
            # is written as `\u2192`, and the replacement below does not find
            # it. Then the two views seem different when they are not.
            text = yaml.safe_dump(view["sections"], sort_keys=True, allow_unicode=True)
            return text.replace(prefix, "P").replace(route, "R").replace(icon, "I")

        assert normalise(
            morning,
            MORNING_PREFIX,
            "Short Hills → New York Penn",
            "mdi:weather-sunset-up",
        ) == normalise(
            evening,
            EVENING_PREFIX,
            "New York Penn → Short Hills",
            "mdi:weather-night",
        )

    def test_each_view_keeps_the_path_the_blueprint_links_to(self) -> None:
        """If you rename a view, the tap on the Live Activity stops working with no error."""
        assert [view["path"] for view in views()][1:] == ["morning", "evening"]


class TestNowFollowsTheClock:
    """The first tab shows the commute for the time of day."""

    def test_it_is_the_view_a_bare_dashboard_url_opens(self) -> None:
        """Home Assistant opens the first view, so the order is important."""
        assert views()[0]["path"] == "now"

    def test_it_shows_the_same_cards_as_each_commute_tab(self) -> None:
        now, morning, evening = views()

        assert [section["cards"] for section in now["sections"]] == [
            morning["sections"][0]["cards"],
            evening["sections"][0]["cards"],
        ]

    def test_exactly_one_commute_shows_at_any_hour(self) -> None:
        """A gap gives an empty page, and an overlap gives two countdowns."""
        windows = []
        for section in views()[0]["sections"]:
            (condition,) = section["visibility"]
            assert condition["condition"] == "time"
            windows.append((condition["after"], condition["before"]))
        morning, evening = windows

        assert morning == ("03:00", "12:00")
        assert evening == morning[::-1]

    def test_the_commute_tabs_are_never_hidden(self) -> None:
        """A tap on a Live Activity must not open an empty page."""
        for view in views()[1:]:
            assert "visibility" not in view["sections"][0]
