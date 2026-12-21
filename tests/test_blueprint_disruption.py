"""The disruption blueprint, run as a real automation.

Its main job is to decide when *not* to send a message. The delay in a reason
changes a little at each poll ("is 6 minutes late" becomes "is 7 minutes
late"). When the blueprint compared the text, it once sent five notifications
in seven minutes for a train whose state had not changed. All the tests below
are versions of that case.

The blueprint gets its action as an input. So these tests give it a call to a
mock service, and read what the service got.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import async_mock_service

BLUEPRINT = "njtransit/commute_disruption.yaml"
SOURCE = (
    Path(__file__).resolve().parent.parent
    / "blueprints/automation/njtransit/commute_disruption.yaml"
)

SENSOR = "binary_sensor.short_hills_station_to_new_york_penn_station_commute_disrupted"

LATE = "Train 6624 (8:52 AM) is {} minutes late"
CANCELLED = "Train 6320 (8:12 AM) is cancelled"
OTHER_LATE = "Train 6311 (8:28 AM) is {} minutes late"


@pytest.fixture(name="alerts")
def alerts_fixture(hass: HomeAssistant) -> list[ServiceCall]:
    """Record the messages that the blueprint decided to send."""
    return async_mock_service(hass, "notify", "commute")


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
                "alias": "disruption under test",
                "use_blueprint": {
                    "path": BLUEPRINT,
                    "input": {
                        "disruption_sensor": SENSOR,
                        "notification_action": [
                            {
                                "action": "notify.commute",
                                "data": {
                                    "message": "{{ fresh_reasons | join('; ') }}",
                                    "title": "{{ commute_name }}",
                                },
                            }
                        ],
                        **inputs,
                    },
                },
            }
        },
    )
    await hass.async_block_till_done()


def set_reasons(hass: HomeAssistant, reasons: list[str]) -> None:
    """Set a new list of reasons on the disruption sensor."""
    hass.states.async_set(
        SENSOR,
        "on" if reasons else "off",
        {
            "friendly_name": "Short Hills Station to New York Penn Station "
            "Commute disrupted",
            "reasons": reasons,
        },
    )


def messages(calls: list[ServiceCall]) -> list[str]:
    """Return the message text of each alert sent."""
    return [call.data["message"] for call in calls]


async def test_a_new_problem_is_announced(
    hass: HomeAssistant, alerts: list[ServiceCall]
) -> None:
    """The normal case. All tests below check that nothing is sent."""
    await install(hass)
    set_reasons(hass, [])
    await hass.async_block_till_done()

    set_reasons(hass, [CANCELLED])
    await hass.async_block_till_done()

    assert messages(alerts) == [CANCELLED]


async def test_a_delay_drifting_inside_its_band_is_silent(
    hass: HomeAssistant, alerts: list[ServiceCall]
) -> None:
    """The failure that caused us to write this blueprint again.

    A train that is 5, then 6, then 7 minutes late is one fact that did not
    change, with three different strings. When the blueprint compared the
    text, it sent a message for each one: five notifications in seven
    minutes, on a real phone.
    """
    await install(hass)
    set_reasons(hass, [])
    await hass.async_block_till_done()

    set_reasons(hass, [LATE.format(5)])
    await hass.async_block_till_done()
    assert len(alerts) == 1, "the first report of a late train is news"

    for minutes in (6, 7, 8, 9):
        set_reasons(hass, [LATE.format(minutes)])
        await hass.async_block_till_done()

    assert len(alerts) == 1, "drifting inside a five-minute band spoke again"


async def test_crossing_into_a_worse_band_is_announced(
    hass: HomeAssistant, alerts: list[ServiceCall]
) -> None:
    """Debouncing must not stop all messages. Ten minutes is a different problem."""
    await install(hass)
    set_reasons(hass, [])
    await hass.async_block_till_done()

    set_reasons(hass, [LATE.format(6)])
    await hass.async_block_till_done()
    set_reasons(hass, [LATE.format(12)])
    await hass.async_block_till_done()

    assert messages(alerts) == [LATE.format(6), LATE.format(12)]


async def test_a_train_recovering_says_nothing(
    hass: HomeAssistant, alerts: list[ServiceCall]
) -> None:
    """News, but good news, and an alert is not for that.

    When the blueprint checked if the group changed, and not if it increased,
    it sent a message when a train went from 12 minutes late to 6. On a phone,
    that looks the same as a new problem.
    """
    await install(hass)
    set_reasons(hass, [])
    await hass.async_block_till_done()

    set_reasons(hass, [LATE.format(12)])
    await hass.async_block_till_done()
    set_reasons(hass, [LATE.format(6)])
    await hass.async_block_till_done()

    assert messages(alerts) == [LATE.format(12)]


async def test_the_message_carries_the_real_delay_not_the_band(
    hass: HomeAssistant, alerts: list[ServiceCall]
) -> None:
    """Debouncing applies only to the decision to send, never to the text.

    The groups are only for comparison. A notification that says "is 10
    minutes late" when the train is 12 minutes late would put the group into
    the text.
    """
    await install(hass)
    set_reasons(hass, [])
    await hass.async_block_till_done()

    set_reasons(hass, [LATE.format(12)])
    await hass.async_block_till_done()

    assert messages(alerts) == ["Train 6624 (8:52 AM) is 12 minutes late"]


async def test_a_second_train_failing_mid_disruption_is_announced(
    hass: HomeAssistant, alerts: list[ServiceCall]
) -> None:
    """The reason that this uses a trigger on the attribute, not on the state.

    The sensor is already `on`, so a state trigger would send nothing for
    the rest of the disruption.
    """
    await install(hass)
    set_reasons(hass, [])
    await hass.async_block_till_done()

    set_reasons(hass, [LATE.format(6)])
    await hass.async_block_till_done()
    set_reasons(hass, [LATE.format(6), CANCELLED])
    await hass.async_block_till_done()

    assert messages(alerts) == [LATE.format(6), CANCELLED]


async def test_an_unchanged_cancellation_is_not_repeated(
    hass: HomeAssistant, alerts: list[ServiceCall]
) -> None:
    """Cancellations have no part that changes, so they are compared as they are."""
    await install(hass)
    set_reasons(hass, [])
    await hass.async_block_till_done()

    set_reasons(hass, [CANCELLED])
    await hass.async_block_till_done()
    set_reasons(hass, [CANCELLED, OTHER_LATE.format(7)])
    await hass.async_block_till_done()

    assert messages(alerts) == [CANCELLED, OTHER_LATE.format(7)]


async def test_a_problem_clearing_is_not_an_alert(
    hass: HomeAssistant, alerts: list[ServiceCall]
) -> None:
    """The list only gets shorter, so it has nothing new."""
    await install(hass)
    set_reasons(hass, [])
    await hass.async_block_till_done()

    set_reasons(hass, [CANCELLED])
    await hass.async_block_till_done()
    set_reasons(hass, [])
    await hass.async_block_till_done()

    assert messages(alerts) == [CANCELLED]


async def test_nothing_is_sent_outside_the_commute_window(
    hass: HomeAssistant, alerts: list[ServiceCall]
) -> None:
    """A cancellation at 3 a.m. must not wake anyone."""
    hass.states.async_set("schedule.commute", "off")
    await install(hass, commute_window=["schedule.commute"])
    set_reasons(hass, [])
    await hass.async_block_till_done()

    set_reasons(hass, [CANCELLED])
    await hass.async_block_till_done()

    assert alerts == []


async def test_nothing_is_sent_on_a_day_off(
    hass: HomeAssistant, alerts: list[ServiceCall]
) -> None:
    """A cancellation on a holiday is not news for a person at home."""
    hass.states.async_set("binary_sensor.workday", "off")
    await install(hass, commute_day=["binary_sensor.workday"])
    set_reasons(hass, [])
    await hass.async_block_till_done()

    set_reasons(hass, [CANCELLED])
    await hass.async_block_till_done()

    assert alerts == []


async def test_every_commute_day_entity_must_be_on(
    hass: HomeAssistant, alerts: list[ServiceCall]
) -> None:
    """More than one day entity uses AND. Windows do not.

    Each one is a separate reason to send nothing (a public holiday, a day
    off, a trip). So on a workday that is also a vacation day, the blueprint
    must send nothing.
    """
    hass.states.async_set("binary_sensor.workday", "on")
    hass.states.async_set("input_boolean.day_off", "off")
    await install(hass, commute_day=["binary_sensor.workday", "input_boolean.day_off"])
    set_reasons(hass, [])
    await hass.async_block_till_done()

    set_reasons(hass, [CANCELLED])
    await hass.async_block_till_done()
    assert alerts == []

    hass.states.async_set("input_boolean.day_off", "on")
    set_reasons(hass, [])
    await hass.async_block_till_done()
    set_reasons(hass, [CANCELLED])
    await hass.async_block_till_done()
    assert messages(alerts) == [CANCELLED]


async def test_an_unset_window_does_not_block_everything(
    hass: HomeAssistant, alerts: list[ServiceCall]
) -> None:
    """An empty list means "no limit", not "never".

    If it meant "never", this input would stop the whole automation, with no
    message, for all users who did not set it. Empty is the default.
    """
    await install(hass)
    set_reasons(hass, [])
    await hass.async_block_till_done()

    set_reasons(hass, [CANCELLED])
    await hass.async_block_till_done()

    assert messages(alerts) == [CANCELLED]


async def test_a_sensor_without_reasons_yet_is_read_as_empty(
    hass: HomeAssistant, alerts: list[ServiceCall], caplog: pytest.LogCaptureFixture
) -> None:
    """A state with no ``reasons`` attribute is an empty list, with no warning.

    The sensor has no attributes while it is unavailable (at startup, or when
    the integration reloads). Before, a read of ``attributes.reasons`` from
    such a state logged a template variable warning at each of those changes,
    but the result was already used as empty.
    """
    await install(hass)
    hass.states.async_set(SENSOR, "unavailable", {})
    await hass.async_block_till_done()

    set_reasons(hass, [CANCELLED])
    await hass.async_block_till_done()

    assert messages(alerts) == [CANCELLED]
    assert "has no attribute 'reasons'" not in caplog.text
