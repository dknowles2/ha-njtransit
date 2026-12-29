"""The Live Activity blueprint, run as a real automation.

The Python tests did not find any of the blueprint bugs in this repository, but
you could see all of them on a phone: a countdown to a cancelled train, a
notification on a day off, and `as_timestamp` raising an error on `unknown` for
the twenty hours a day when there is no train. The integration does not own
that logic, so tests of the integration could not find these bugs.

So here, the blueprint is loaded into Home Assistant and triggered, as in
real use. The test sets the commute's sensors by hand, and does not run the
integration. The blueprint reads entity IDs and does not know where they come
from. With states set by hand, a blueprint failure does not look like an API
failure.
"""

from __future__ import annotations

import shutil
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.setup import async_setup_component
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM
from pytest_homeassistant.common import async_mock_service

from custom_components.njtransit.api.parsing import TZ

BLUEPRINT = "njtransit/favorite_live_activity.yaml"
SOURCE = (
    Path(__file__).resolve().parent.parent
    / "blueprints/automation/njtransit/favorite_live_activity.yaml"
)

PREFIX = "sensor.short_hills_station_to_new_york_penn_station"
FAVORITE = f"{PREFIX}_next_favorite"
PROGRESS = f"{PREFIX}_stops_away"
ROWS = [f"{PREFIX}_next_departure", f"{PREFIX}_departure_2", f"{PREFIX}_departure_3"]

# The blueprint gets the name of the action from the selected notify entity.
NOTIFY_ENTITY = "notify.test_phone"
NOTIFY_SERVICE = "mobile_app_test_phone"

MORNING = datetime(2026, 8, 5, 8, 0, tzinfo=TZ)


def departure(
    when: datetime | None,
    *,
    train_id: str = "6320",
    track: str | None = "2",
    signaled_track: str | None = None,
    status: str = "on_time",
    status_text: str = "On time",
    delay: int | None = 0,
    status_raw: str = "in 23 Min",
    origin: tuple[float, float] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Return the state and attributes of one departure sensor.

    `status_raw` is the board's own text, with no change, and it is a live
    countdown. So it changes each minute while you wait. It is a default here,
    not a detail of one test, because it makes a state trigger with no
    attribute fire each minute.
    """
    return (
        when.isoformat() if when else "unknown",
        {
            "device_class": "timestamp",
            "train_id": train_id,
            "track": track,
            "signaled_track": signaled_track,
            "track_source": "board"
            if track
            else ("signaled" if signaled_track else None),
            "status": status,
            "status_text": status_text,
            "status_raw": status_raw,
            "delay_minutes": delay,
            "destination": "New York",
            "crowding": "unknown",
            "cars": [],
            "alerts": [],
            "favorites": ["6320"],
            **(
                {"origin_latitude": origin[0], "origin_longitude": origin[1]}
                if origin
                else {}
            ),
        },
    )


def riding(hass: HomeAssistant) -> None:
    """Put a trip on the progress sensor, as the integration does.

    `on_board` describes the *train*: it has passed the origin, and the
    destination is still ahead. It tells nothing about where the phone is.
    That is why the window must control this.
    """
    hass.states.async_set(
        PROGRESS,
        "unknown",
        {
            "train_id": "6320",
            "on_board": True,
            "eta_at_destination": (MORNING + timedelta(minutes=40)).isoformat(),
            "stops_to_destination": 4,
            "next_stop": "Millburn",
            "minutes_late": 0,
        },
    )


def set_board(hass: HomeAssistant, rows: list[tuple[str, dict[str, Any]]]) -> None:
    """Put a board on the numbered departure sensors."""
    for entity, (state, attributes) in zip(ROWS, rows, strict=False):
        hass.states.async_set(entity, state, attributes)


@pytest.fixture(autouse=True)
def expected_lingering_timers() -> bool:
    """Permit the blueprint's repeating timer to continue after a test.

    It updates on a five-minute `time_pattern`, because the train comes into
    the lead time only as time passes, and no state change tells this. That is
    a real registered timer, not a leak.
    """
    return True


@pytest.fixture(name="notifications")
def notifications_fixture(hass: HomeAssistant) -> list[ServiceCall]:
    """Record what the blueprint sends to the phone."""
    return async_mock_service(hass, "notify", NOTIFY_SERVICE)


async def install(hass: HomeAssistant, **inputs: Any) -> None:
    """Load the real blueprint and make an automation from it."""

    def copy() -> None:
        destination = Path(hass.config.path("blueprints/automation/njtransit"))
        destination.mkdir(parents=True, exist_ok=True)
        shutil.copy(SOURCE, destination / SOURCE.name)

    await hass.async_add_executor_job(copy)

    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "alias": "live activity under test",
                "use_blueprint": {
                    "path": BLUEPRINT,
                    "input": {
                        "favorite_sensor": FAVORITE,
                        "notify_target": NOTIFY_ENTITY,
                        **inputs,
                    },
                },
            }
        },
    )
    await hass.async_block_till_done()


def pushes(calls: list[ServiceCall]) -> list[dict[str, Any]]:
    """Return only the calls that put something on the phone.

    The blueprint uses `clear_notification` to clean up, and it runs at each
    poll that has no change. If we counted it as a notification, we could not
    check that the blueprint "sent nothing".
    """
    return [
        call.data for call in calls if call.data.get("message") != "clear_notification"
    ]


async def test_a_train_inside_the_window_reaches_the_phone(
    hass: HomeAssistant,
    notifications: list[ServiceCall],
    freezer: FrozenDateTimeFactory,
) -> None:
    """The normal case. All tests below check that something is *not* sent."""
    freezer.move_to(MORNING)
    leaves = MORNING + timedelta(minutes=12)
    await install(hass)

    set_board(hass, [departure(leaves)])
    hass.states.async_set(FAVORITE, *departure(leaves))
    await hass.async_block_till_done()

    sent = pushes(notifications)
    assert sent, "nothing reached the phone for a train 12 minutes out"
    activity = sent[0]
    assert activity["data"]["live_update"] is True
    assert activity["data"]["chronometer"] is True
    assert activity["data"]["when"] == int(leaves.timestamp())
    assert "6320" in activity["title"]


async def test_no_train_at_all_renders_without_raising(
    hass: HomeAssistant,
    notifications: list[ServiceCall],
    caplog: pytest.LogCaptureFixture,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The failure that was in the log, and the reason that this file exists.

        as_timestamp got invalid input 'unknown' ... but no default was
        specified

    Variables are rendered at each trigger, for all branches of the actions.
    So an expression that is safe only when an activity shows stops the whole
    automation for the twenty hours a day when there is no train.
    """
    freezer.move_to(MORNING)
    await install(hass)

    set_board(hass, [departure(None)])
    hass.states.async_set(FAVORITE, *departure(None))
    await hass.async_block_till_done()

    assert "as_timestamp" not in caplog.text
    assert "Error rendering variables" not in caplog.text
    assert pushes(notifications) == []


async def test_nothing_is_sent_outside_the_commute_window(
    hass: HomeAssistant,
    notifications: list[ServiceCall],
    freezer: FrozenDateTimeFactory,
) -> None:
    """A schedule that does not include a day must stop the activity on that day.

    In its first weeks, the window only reset the dismissed flag. So with a
    commute schedule from Tuesday to Thursday, the countdown still showed on a
    Friday. Location cannot do this: on a day when you work from home, you
    are at the same place as when you are about to travel.
    """
    freezer.move_to(MORNING)
    leaves = MORNING + timedelta(minutes=12)
    hass.states.async_set("schedule.commute", "off")
    await install(hass, commute_window=["schedule.commute"])

    set_board(hass, [departure(leaves)])
    hass.states.async_set(FAVORITE, *departure(leaves))
    await hass.async_block_till_done()

    assert pushes(notifications) == []


async def test_the_arrival_countdown_is_gated_by_the_window_too(
    hass: HomeAssistant,
    notifications: list[ServiceCall],
    freezer: FrozenDateTimeFactory,
) -> None:
    """The second time that a day off got a notification, and the more difficult part.

    The window controlled the departure countdown, but not the arrival
    countdown. The reason was that a window that ends at 10:00 must not stop
    the countdown of a train that arrives at 10:30. That assumed that
    `on_board` means "you are on this train". It does not. It means that the
    train has passed your station, which occurs each weekday, also when you
    are not on it.

    So on a Monday off, the favorite train left Short Hills, `on_board`
    became true, and a Lock Screen showed an arrival countdown at 07:35. It
    stopped only because the owner tapped Dismiss.
    """
    freezer.move_to(MORNING)
    hass.states.async_set("schedule.commute", "off")
    await install(hass, commute_window=["schedule.commute"])

    # The board removed this train, because it left. Nothing here tells where
    # the phone is, and that is the problem.
    riding(hass)
    # The favorite sensor is a trigger and the progress sensor is not. So the
    # trip must be set before this line. If not, nothing runs again.
    hass.states.async_set(FAVORITE, "unknown", {"favorites": ["6320"]})
    await hass.async_block_till_done()

    assert pushes(notifications) == []


async def test_the_arrival_countdown_still_runs_inside_the_window(
    hass: HomeAssistant,
    notifications: list[ServiceCall],
    freezer: FrozenDateTimeFactory,
) -> None:
    """The check must not stop the part that is useful.

    A check on the window and a check on location are different decisions.
    The zones for waiting are the places where you are not when the train
    moves. So location does not control `riding`.
    """
    freezer.move_to(MORNING)
    hass.states.async_set("schedule.commute", "on")
    await install(hass, commute_window=["schedule.commute"])

    riding(hass)
    # The favorite sensor is a trigger and the progress sensor is not. So the
    # trip must be set before this line. If not, nothing runs again.
    hass.states.async_set(FAVORITE, "unknown", {"favorites": ["6320"]})
    await hass.async_block_till_done()

    [sent] = pushes(notifications)
    assert "Millburn" in str(sent)


async def test_a_working_from_home_day_inside_the_window_is_silent(
    hass: HomeAssistant,
    notifications: list[ServiceCall],
    freezer: FrozenDateTimeFactory,
) -> None:
    """The window tells when you travel. The commute day tells if you travel.

    A commute schedule is the same each Monday. So on a Monday when you work
    from home, the schedule is on, you are at home, and the favorite train is
    due. All that the window and location can see says "send it". Only a day
    sensor can say no.
    """
    freezer.move_to(MORNING)
    leaves = MORNING + timedelta(minutes=12)
    hass.states.async_set("schedule.commute", "on")
    hass.states.async_set("binary_sensor.commuting_today", "off")
    await install(
        hass,
        commute_window=["schedule.commute"],
        commute_day=["binary_sensor.commuting_today"],
    )

    set_board(hass, [departure(leaves)])
    hass.states.async_set(FAVORITE, *departure(leaves))
    await hass.async_block_till_done()

    assert pushes(notifications) == []


async def test_the_arrival_countdown_is_gated_by_the_commute_day_too(
    hass: HomeAssistant,
    notifications: list[ServiceCall],
    freezer: FrozenDateTimeFactory,
) -> None:
    """The favorite still leaves on a day off, and `on_board` still becomes true.

    That is how a day off got an arrival countdown one time already, through
    the window. The day check must stop the same problem.
    """
    freezer.move_to(MORNING)
    hass.states.async_set("schedule.commute", "on")
    hass.states.async_set("binary_sensor.commuting_today", "off")
    await install(
        hass,
        commute_window=["schedule.commute"],
        commute_day=["binary_sensor.commuting_today"],
    )

    riding(hass)
    hass.states.async_set(FAVORITE, "unknown", {"favorites": ["6320"]})
    await hass.async_block_till_done()

    assert pushes(notifications) == []


async def test_every_commute_day_entity_has_to_be_on(
    hass: HomeAssistant,
    notifications: list[ServiceCall],
    freezer: FrozenDateTimeFactory,
) -> None:
    """Days use AND: each day that is off is a separate reason to send nothing."""
    freezer.move_to(MORNING)
    leaves = MORNING + timedelta(minutes=12)
    hass.states.async_set("binary_sensor.workday", "on")
    hass.states.async_set("input_boolean.in_office", "off")
    await install(
        hass, commute_day=["binary_sensor.workday", "input_boolean.in_office"]
    )

    set_board(hass, [departure(leaves)])
    hass.states.async_set(FAVORITE, *departure(leaves))
    await hass.async_block_till_done()
    assert pushes(notifications) == []

    hass.states.async_set("input_boolean.in_office", "on")
    await hass.async_block_till_done()
    assert len(pushes(notifications)) == 1


async def test_turning_a_commute_day_off_clears_an_active_activity(
    hass: HomeAssistant,
    notifications: list[ServiceCall],
    freezer: FrozenDateTimeFactory,
) -> None:
    """Turning a commute-day helper off clears the Lock Screen right away.

    Without a trigger on `commute_day`, an activity already on the phone
    would wait for the next board change or five-minute refresh to go away.
    """
    freezer.move_to(MORNING)
    leaves = MORNING + timedelta(minutes=12)
    hass.states.async_set("input_boolean.in_office", "on")
    await install(hass, commute_day=["input_boolean.in_office"])

    set_board(hass, [departure(leaves)])
    hass.states.async_set(FAVORITE, *departure(leaves))
    await hass.async_block_till_done()
    assert len(pushes(notifications)) == 1

    notifications.clear()
    hass.states.async_set("input_boolean.in_office", "off")
    await hass.async_block_till_done()

    assert pushes(notifications) == []
    clears = [
        call.data
        for call in notifications
        if call.data.get("message") == "clear_notification"
    ]
    assert len(clears) == 2


async def test_an_attribute_change_on_a_commute_day_does_not_repush(
    hass: HomeAssistant,
    notifications: list[ServiceCall],
    freezer: FrozenDateTimeFactory,
) -> None:
    """Only on/off transitions on `commute_day` refresh the activity.

    A Workday or template binary sensor can update its attributes while its
    state stays `on`. Because `trigger.entity_id != source` marks the update
    as changed, an unfiltered state trigger would re-push an unchanged
    activity on each attribute update.
    """
    freezer.move_to(MORNING)
    leaves = MORNING + timedelta(minutes=12)
    hass.states.async_set("binary_sensor.workday", "on", {"days_offset": 0})
    await install(hass, commute_day=["binary_sensor.workday"])

    set_board(hass, [departure(leaves)])
    hass.states.async_set(FAVORITE, *departure(leaves))
    await hass.async_block_till_done()
    assert len(pushes(notifications)) == 1

    notifications.clear()
    hass.states.async_set("binary_sensor.workday", "on", {"days_offset": 1})
    await hass.async_block_till_done()

    assert notifications == []


async def test_a_cancelled_board_is_not_counted_down_to(
    hass: HomeAssistant,
    notifications: list[ServiceCall],
    freezer: FrozenDateTimeFactory,
) -> None:
    """During a line suspension, the correct Live Activity is no Live Activity.

    A cancelled train stays on the board, so that you can see it. So "the
    next train" is not "the next train that you can take". A countdown to a
    departure looks like a train that will come, and a Lock Screen has no
    space to explain.
    """
    freezer.move_to(MORNING)
    await install(hass, follow_any_train=True)

    cancelled = [
        departure(
            MORNING + timedelta(minutes=offset),
            train_id=train,
            status="cancelled",
            status_text="Cancelled",
            delay=None,
        )
        for offset, train in ((12, "6918"), (72, "6920"), (132, "6922"))
    ]
    set_board(hass, cancelled)
    hass.states.async_set(FAVORITE, *departure(None))
    await hass.async_block_till_done()

    assert pushes(notifications) == []


async def test_the_fallback_skips_past_a_cancelled_first_row(
    hass: HomeAssistant,
    notifications: list[ServiceCall],
    freezer: FrozenDateTimeFactory,
) -> None:
    """One cancelled train is not a suspension: use the next train that you can take."""
    freezer.move_to(MORNING)
    boardable = MORNING + timedelta(minutes=20)
    await install(hass, follow_any_train=True)

    set_board(
        hass,
        [
            departure(
                MORNING + timedelta(minutes=12),
                train_id="6918",
                status="cancelled",
                status_text="Cancelled",
                delay=None,
            ),
            departure(boardable, train_id="6920"),
            departure(MORNING + timedelta(minutes=80), train_id="6922"),
        ],
    )
    hass.states.async_set(FAVORITE, *departure(None))
    await hass.async_block_till_done()

    sent = pushes(notifications)
    assert sent, "a boardable train was available and nothing was sent"
    assert "6920" in sent[-1]["title"]
    assert sent[-1]["data"]["when"] == int(boardable.timestamp())


async def test_an_update_does_not_interrupt(
    hass: HomeAssistant,
    notifications: list[ServiceCall],
    freezer: FrozenDateTimeFactory,
) -> None:
    """The activity replaces what is on the screen. It does not make an alert.

    The same `tag` stops a stack of notifications. We thought that it also
    stopped the sound. It does not: without an interruption level, iOS makes
    an alert for each push. So when a train got a track and then became late,
    the watch vibrated for each one. The other notification always set this,
    but the activity, which is sent much more often, did not.
    """
    freezer.move_to(MORNING)
    await install(hass)

    hass.states.async_set(FAVORITE, *departure(MORNING + timedelta(minutes=12)))
    await hass.async_block_till_done()

    [activity] = pushes(notifications)
    assert activity["data"]["push"]["interruption-level"] == "passive"


async def test_the_boards_own_countdown_is_not_news(
    hass: HomeAssistant,
    notifications: list[ServiceCall],
    freezer: FrozenDateTimeFactory,
) -> None:
    """One minute that passes is not a reason to send a push.

    `status_raw` changes from "in 23 Min" to "in 22 Min" each minute, and a
    state trigger with no attribute fires when any attribute changes. So the
    phone got a new copy of the same activity each minute while you waited.
    The chronometer on the phone must count down between updates. That is
    why the blueprint says that it does not send an update each minute.
    """
    freezer.move_to(MORNING)
    leaves = MORNING + timedelta(minutes=23)
    await install(hass)

    hass.states.async_set(FAVORITE, *departure(leaves))
    await hass.async_block_till_done()
    assert len(pushes(notifications)) == 1, "the first activity did not go out"

    hass.states.async_set(FAVORITE, *departure(leaves, status_raw="in 22 Min"))
    await hass.async_block_till_done()

    assert len(pushes(notifications)) == 1, "a minute of the countdown woke the phone"


async def test_a_track_appearing_is_news(
    hass: HomeAssistant,
    notifications: list[ServiceCall],
    freezer: FrozenDateTimeFactory,
) -> None:
    """The other half of the same check, and the reason that it lists fields.

    It is safe to stop the update each minute only if all that a commuter
    reads is still sent. People wait for the track. That is why they look at
    the Lock Screen.
    """
    freezer.move_to(MORNING)
    leaves = MORNING + timedelta(minutes=23)
    await install(hass)

    hass.states.async_set(FAVORITE, *departure(leaves, track=None))
    await hass.async_block_till_done()

    hass.states.async_set(
        FAVORITE, *departure(leaves, track="4", status_raw="in 22 Min")
    )
    await hass.async_block_till_done()

    sent = pushes(notifications)
    assert len(sent) == 2, "the track was posted and the activity did not say so"
    assert "Track 4" in sent[-1]["title"]


async def test_a_signaled_track_is_shown_as_likely(
    hass: HomeAssistant,
    notifications: list[ServiceCall],
    freezer: FrozenDateTimeFactory,
) -> None:
    """Before the board shows a track, the signal system's platform is shown,
    marked as "likely"."""
    freezer.move_to(MORNING)
    leaves = MORNING + timedelta(minutes=20)
    await install(hass)

    hass.states.async_set(FAVORITE, *departure(leaves, track=None, signaled_track="3"))
    await hass.async_block_till_done()

    sent = pushes(notifications)
    assert sent
    assert "Track 3 (likely)" in sent[-1]["title"]


async def test_a_signaled_track_appearing_is_news(
    hass: HomeAssistant,
    notifications: list[ServiceCall],
    freezer: FrozenDateTimeFactory,
) -> None:
    """The same check as a board track: people wait for this field."""
    freezer.move_to(MORNING)
    leaves = MORNING + timedelta(minutes=23)
    await install(hass)

    hass.states.async_set(FAVORITE, *departure(leaves, track=None))
    await hass.async_block_till_done()
    hass.states.async_set(
        FAVORITE,
        *departure(leaves, track=None, signaled_track="3", status_raw="in 22 Min"),
    )
    await hass.async_block_till_done()

    sent = pushes(notifications)
    assert len(sent) == 2, "the signal arrived and the activity did not say so"
    assert "Track 3 (likely)" in sent[-1]["title"]


async def test_the_board_posting_drops_the_likely(
    hass: HomeAssistant,
    notifications: list[ServiceCall],
    freezer: FrozenDateTimeFactory,
) -> None:
    """When the board shows the track, "likely" is removed. If the board does
    not agree with the signal, the board is always used."""
    freezer.move_to(MORNING)
    leaves = MORNING + timedelta(minutes=12)
    await install(hass)

    hass.states.async_set(FAVORITE, *departure(leaves, track=None, signaled_track="3"))
    await hass.async_block_till_done()
    hass.states.async_set(
        FAVORITE,
        *departure(leaves, track="4", signaled_track="3", status_raw="in 11 Min"),
    )
    await hass.async_block_till_done()

    sent = pushes(notifications)
    assert len(sent) == 2, "the board posted and the activity did not say so"
    assert "Track 4" in sent[-1]["title"]
    assert "likely" not in sent[-1]["title"]
    assert "3" not in sent[-1]["title"].split("Track", 1)[1]


# A house, and a station that is a 600-meter walk from it. The numbers are not
# the real numbers, but the positions are the same: the station is far outside
# the radius of the home zone. That is the cause of the bug below.
HOME = (40.7300, -74.3200)
STATION = (40.7250, -74.3240)
FAR_AWAY = (41.5000, -75.5000)
PERSON = "person.test_commuter"


def place(hass: HomeAssistant, where: tuple[float, float]) -> None:
    """Set the commuter's location, and set the home location."""
    hass.config.latitude, hass.config.longitude = HOME
    hass.states.async_set(
        "zone.home",
        "0",
        {"latitude": HOME[0], "longitude": HOME[1], "radius": 100, "passive": False},
    )
    hass.states.async_set(
        PERSON, "not_home", {"latitude": where[0], "longitude": where[1]}
    )


async def test_standing_on_the_platform_counts_as_being_near_the_train(
    hass: HomeAssistant,
    notifications: list[ServiceCall],
    freezer: FrozenDateTimeFactory,
) -> None:
    """The bug, measured on the live installation three mornings in a row.

    With zones set, the location check only asked if the phone was in one of
    them, and a station that you walk to is not in the home zone. So the
    activity appeared at home and was cleared during the walk. The countdown
    went away a few minutes before its train came, which is when you need it
    most.

    The real distances were 36 m from the origin and 638 m from a 100 m home
    zone. The positions here have the same layout.
    """
    freezer.move_to(MORNING)
    leaves = MORNING + timedelta(minutes=12)
    place(hass, STATION)
    await install(hass, presence_entity=PERSON, presence_zones=["zone.home"])

    hass.states.async_set(FAVORITE, *departure(leaves, origin=STATION))
    await hass.async_block_till_done()

    assert pushes(notifications), "the activity was cleared while at the station"


async def test_a_different_town_is_still_too_far(
    hass: HomeAssistant,
    notifications: list[ServiceCall],
    freezer: FrozenDateTimeFactory,
) -> None:
    """The check must still stop the activity when it should.

    The station radius must not make the result "always near". A place one
    hour away is not in a zone and not at the origin. This input exists to
    stop a countdown on the Lock Screen to a train from a station that is far
    from you.
    """
    freezer.move_to(MORNING)
    leaves = MORNING + timedelta(minutes=12)
    place(hass, FAR_AWAY)
    await install(hass, presence_entity=PERSON, presence_zones=["zone.home"])

    hass.states.async_set(FAVORITE, *departure(leaves, origin=STATION))
    await hass.async_block_till_done()

    assert pushes(notifications) == [], "a train an hour away reached the phone"


async def test_being_in_a_named_zone_still_counts(
    hass: HomeAssistant,
    notifications: list[ServiceCall],
    freezer: FrozenDateTimeFactory,
) -> None:
    """The original behavior. The station radius is an addition to it.

    The evening commute is set up like this: an office zone at the other end,
    far from the radius of the origin. So a zone match must still work
    alone.
    """
    freezer.move_to(MORNING)
    leaves = MORNING + timedelta(minutes=12)
    place(hass, HOME)
    await install(hass, presence_entity=PERSON, presence_zones=["zone.home"])

    hass.states.async_set(FAVORITE, *departure(leaves, origin=FAR_AWAY))
    await hass.async_block_till_done()

    assert pushes(notifications), "being at home in the home zone was not enough"


async def test_a_delayed_train_past_scheduled_time_stays_on_screen(
    hass: HomeAssistant,
    notifications: list[ServiceCall],
    freezer: FrozenDateTimeFactory,
) -> None:
    """A late train must count down to its expected departure, and not go away.

    When a train is 15 minutes late and its timetable time was 5 minutes
    ago, it leaves in 10 minutes. `minutes_out` and `when` use
    `scheduled + delay_minutes`, so the Live Activity stays on the Lock Screen
    until the train leaves.
    """
    freezer.move_to(MORNING)
    scheduled = MORNING - timedelta(minutes=5)
    estimated = scheduled + timedelta(minutes=15)
    await install(hass)

    hass.states.async_set(
        FAVORITE,
        *departure(
            scheduled,
            status="delayed",
            status_text="15 min late",
            delay=15,
        ),
    )
    await hass.async_block_till_done()

    sent = pushes(notifications)
    assert sent, "a train 15 min late vanished once its scheduled time passed"
    activity = sent[0]
    assert activity["data"]["live_update"] is True
    assert activity["data"]["chronometer"] is True
    assert activity["data"]["when"] == int(estimated.timestamp())
    assert "15 min late" in activity["title"]


async def test_a_departed_delayed_train_does_not_keep_counting_down(
    hass: HomeAssistant,
    notifications: list[ServiceCall],
    freezer: FrozenDateTimeFactory,
) -> None:
    """When the board shows departed, do not add delay_minutes again."""
    freezer.move_to(MORNING)
    scheduled = MORNING - timedelta(minutes=5)
    await install(hass)

    hass.states.async_set(
        FAVORITE,
        *departure(
            scheduled,
            status="departed",
            status_text="Departed",
            delay=15,
        ),
    )
    await hass.async_block_till_done()

    assert pushes(notifications) == []


async def test_a_cancelled_favourite_omits_chronometer_and_when(
    hass: HomeAssistant,
    notifications: list[ServiceCall],
    freezer: FrozenDateTimeFactory,
) -> None:
    """Show a cancelled favorite, but never with a timer.

    A countdown to a cancelled train looks like a train that will come. Do
    not send `chronometer` and `when` (or a signal track), so that the Lock
    Screen shows the cancellation with no countdown.
    """
    freezer.move_to(MORNING)
    leaves = MORNING + timedelta(minutes=12)
    await install(hass)

    hass.states.async_set(
        FAVORITE,
        *departure(
            leaves,
            track=None,
            signaled_track="3",
            status="cancelled",
            status_text="Cancelled",
            delay=None,
        ),
    )
    await hass.async_block_till_done()

    sent = pushes(notifications)
    assert sent, "a cancelled favourite should still notify the rider"
    activity = sent[0]
    assert activity["data"]["live_update"] is True
    assert "chronometer" not in activity["data"]
    assert "when" not in activity["data"]
    assert "Cancelled" in activity["title"]
    assert "Track" not in activity["title"]


async def test_zone_radius_is_honoured_under_us_customary_units(
    hass: HomeAssistant,
    notifications: list[ServiceCall],
    freezer: FrozenDateTimeFactory,
) -> None:
    """`distance()` gives miles on US installations, but the zone radius is in meters.

    When the code multiplied miles by 1000, not by 1609.344, all zone radii
    became 61% larger: 130 m (~0.081 mi) from a 100 m zone looked like 81 m,
    and it matched.
    """
    hass.config.units = US_CUSTOMARY_SYSTEM
    freezer.move_to(MORNING)
    leaves = MORNING + timedelta(minutes=12)

    # 0.00117 deg latitude is ~130 m north of HOME: outside a 100 m zone,
    # but with the old bug, 130 m in miles (~0.0808) * 1000 = 80.8 <= 100.
    just_outside = (HOME[0] + 0.00117, HOME[1])
    place(hass, just_outside)
    await install(hass, presence_entity=PERSON, presence_zones=["zone.home"])

    hass.states.async_set(FAVORITE, *departure(leaves, origin=FAR_AWAY))
    await hass.async_block_till_done()

    assert pushes(notifications) == [], (
        "130 m from a 100 m zone matched under US_CUSTOMARY_SYSTEM"
    )

    # 0.00072 deg latitude is ~80 m north of HOME: really inside the 100 m zone.
    just_inside = (HOME[0] + 0.00072, HOME[1])
    hass.states.async_set(
        PERSON, "home", {"latitude": just_inside[0], "longitude": just_inside[1]}
    )
    hass.states.async_set(FAVORITE, *departure(leaves, track="5", origin=FAR_AWAY))
    await hass.async_block_till_done()

    assert pushes(notifications), "80 m from a 100 m zone did not match under US units"
