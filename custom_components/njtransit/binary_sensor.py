"""The disruption sensor, which combines the two feeds.

This is the most important entity of the integration. Each NJ Transit feed
has problems that the other feed does not show. During the recorded
disruption, the alert feed named trains 309, 6311, 6324 and 6607. At the same
time, the board showed 6320 as cancelled, and no other place mentioned it. If
you watch only one feed, you miss real problems.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api.models import Departure, SystemAlert, TrainStatus
from .api.parsing import now_local
from .const import (
    CONF_DELAY_THRESHOLD,
    CONF_LOOKAHEAD,
    DEFAULT_DELAY_THRESHOLD,
    DEFAULT_LOOKAHEAD,
)
from .coordinator import NJTransitConfigEntry
from .entity import NJTransitEntity


def _clock(when: datetime) -> str:
    """Format a departure time for a reason in plain words.

    `%-I` would be simpler, but it does not work on all platforms. So the
    code removes the leading zero itself.
    """
    return when.strftime("%I:%M %p").lstrip("0")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NJTransitConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the disruption sensor for a commute."""
    async_add_entities([DisruptionSensor(entry)])


class DisruptionSensor(NJTransitEntity, BinarySensorEntity):
    """Whether this commute has a problem now.

    There are three separate conditions. The sensor is on if one or more is
    true:

    1. The board shows a train as cancelled.
    2. A train is late by the delay threshold or more.
    3. A live alert names a train.

    A departure board alone cannot give you the third. An alert feed alone
    cannot give you the first. The sensor needs both feeds.
    """

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_translation_key = "disrupted"

    def __init__(self, entry: NJTransitConfigEntry) -> None:
        """Initialize the sensor."""
        super().__init__(entry, "disrupted")
        self._threshold = int(
            entry.options.get(CONF_DELAY_THRESHOLD, DEFAULT_DELAY_THRESHOLD)
        )
        self._lookahead = timedelta(
            minutes=int(entry.options.get(CONF_LOOKAHEAD, DEFAULT_LOOKAHEAD))
        )

    async def async_added_to_hass(self) -> None:
        """Also listen to the alert feed, which is a different coordinator."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self.runtime.status.async_add_listener(self._handle_status_update)
        )

    @callback
    def _handle_status_update(self) -> None:
        """Update the state when the alert feed changes."""
        self.async_write_ha_state()

    def _upcoming(self) -> list[Departure]:
        """Return the departures of this commute in the lookahead period."""
        horizon = now_local() + self._lookahead
        return [
            departure for departure in self.departures if departure.scheduled <= horizon
        ]

    def _live_alerts(self) -> tuple[SystemAlert, ...]:
        """Return the live problems now, and ignore planned advisories."""
        return tuple(
            alert for alert in self.runtime.status.data or () if not alert.is_advisory
        )

    def _reasons(self) -> list[str]:
        """Return the reasons, in plain words, why this commute has a problem."""
        alerts = self._live_alerts()
        reasons: list[str] = []

        for departure in self._upcoming():
            when = _clock(departure.scheduled)

            if departure.status is TrainStatus.CANCELLED:
                reasons.append(f"Train {departure.train_id} ({when}) is cancelled")
                continue

            delay = departure.delay_minutes
            if delay is not None and delay >= self._threshold:
                reasons.append(
                    f"Train {departure.train_id} ({when}) is {delay} minutes late"
                )
                continue

            # The code gets here only when the board shows no problem. An
            # integration that reads only the board is wrong in exactly this
            # case.
            for alert in alerts:
                if departure.train_id.upper() in alert.train_ids:
                    reasons.append(
                        f"Train {departure.train_id} ({when}): {alert.message}"
                    )
                    break

        return reasons

    @property
    def is_on(self) -> bool:
        """Return whether the commute is disrupted."""
        return bool(self._reasons())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the reasons, and the trains that have a problem."""
        reasons = self._reasons()
        upcoming = self._upcoming()
        alerts = self._live_alerts()

        affected = [
            departure.train_id
            for departure in upcoming
            if departure.status is TrainStatus.CANCELLED
            or (
                departure.delay_minutes is not None
                and departure.delay_minutes >= self._threshold
            )
            or any(departure.train_id.upper() in alert.train_ids for alert in alerts)
        ]

        return {
            "reasons": reasons,
            "affected_trains": affected,
            "upcoming_trains": [departure.train_id for departure in upcoming],
            "delay_threshold": self._threshold,
            "lookahead_minutes": int(self._lookahead.total_seconds() // 60),
        }
