"""Sensors for the NJ Transit integration."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api.models import CrowdLevel, Departure, SystemAlert, TrainRun
from .api.parsing import alert_line_codes, now_local
from .const import (
    CONF_DEPARTURE_COUNT,
    DEFAULT_DEPARTURE_COUNT,
    MAX_DEPARTURE_COUNT,
)
from .coordinator import NJTransitConfigEntry
from .entity import NJTransitEntity

RAIL_SERVICE = "Rail"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NJTransitConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors for a commute."""
    count = min(
        int(entry.options.get(CONF_DEPARTURE_COUNT, DEFAULT_DEPARTURE_COUNT)),
        MAX_DEPARTURE_COUNT,
    )

    async_add_entities(
        [
            *(DepartureSensor(entry, index) for index in range(count)),
            FavoriteDepartureSensor(entry),
            ProgressSensor(entry),
            DelaySensor(entry),
            CrowdingSensor(entry),
            AlertSensor(entry, advisories=False),
            AlertSensor(entry, advisories=True),
        ]
    )


class DepartureSensor(NJTransitEntity, SensorEntity):
    """The departure time of the Nth usable train.

    "Usable" means that the train goes to the configured destination. So the
    number always means the same thing, which is not true for a row number on
    the board: ``departure_2`` is always the second train that you can take,
    not the second row on the screen.
    """

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, entry: NJTransitConfigEntry, index: int) -> None:
        """Initialize the sensor."""
        super().__init__(entry, f"departure-{index}")
        self._index = index
        if index:
            self._attr_translation_key = "departure"
            self._attr_translation_placeholders = {"index": str(index + 1)}
        else:
            self._attr_translation_key = "next_departure"

    @property
    def native_value(self) -> datetime | None:
        """Return the scheduled departure.

        ``None`` when no more trains run tonight. The state is then unknown,
        not unavailable: the integration works, but there is no train.
        """
        departures = self.departures
        if self._index >= len(departures):
            return None
        return departures[self._index].scheduled

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return details of this departure."""
        departures = self.departures
        if self._index >= len(departures):
            return None

        return _details(
            departures[self._index], self.favorites, self.runtime.status.data
        )


def _details(
    departure: Departure,
    favorites: frozenset[str],
    alerts: tuple[SystemAlert, ...] | None,
) -> dict[str, Any]:
    """Return the attribute payload for one departure.

    The favorite sensor and the numbered departure sensors share this
    function, so they report the same attributes. An automation can then
    read a train from either entity.
    """
    return {
        "train_id": departure.train_id,
        "favorite": departure.train_id.upper() in favorites,
        "destination": departure.destination,
        "line": departure.line,
        "track": departure.track,
        "signaled_track": departure.signaled_track,
        "track_source": departure.track_source,
        "status": departure.status.value,
        "status_raw": departure.status_raw,
        "status_text": departure.status_text,
        "delay_minutes": departure.delay_minutes,
        "inline_message": departure.inline_message,
        "crowding": departure.crowding.value,
        "cars": [
            {
                "number": car.number,
                "position": car.position,
                "crowding": car.level.value,
            }
            for car in departure.cars
        ],
        "alerts": [
            alert.message
            for alert in alerts or ()
            if departure.train_id.upper() in alert.train_ids
        ],
    }


class FavoriteDepartureSensor(NJTransitEntity, SensorEntity):
    """The departure time of the next train that you usually take.

    This is different from ``next_departure``, which is the next usable
    train. A person who takes the same train each day wants to know about
    *their* train. A Lock Screen countdown for a train that they were not
    going to take is not useful.

    ``None`` when no favorite train runs again today, and when there are no
    favorite trains. An empty list means "do not use this feature". It does
    not mean "all trains are favorites".
    """

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_translation_key = "next_favorite"

    def __init__(self, entry: NJTransitConfigEntry) -> None:
        """Initialize the sensor."""
        super().__init__(entry, "next-favorite")

    @property
    def _next(self) -> Departure | None:
        """Return the next favorite train, if there is one."""
        if not self.favorites:
            return None
        return next(
            (d for d in self.departures if d.train_id.upper() in self.favorites),
            None,
        )

    @property
    def native_value(self) -> datetime | None:
        """Return the scheduled departure of the next favorite train."""
        departure = self._next
        return departure.scheduled if departure else None

    @property
    def _commute(self) -> dict[str, Any]:
        """Return facts about the commute, not about one departure.

        `favorites` is here for the same reason. Automations use this entity,
        so all data that an automation needs about the whole commute must be
        here.

        With the coordinates, an automation can stop a countdown when you are
        far from the station. When they are not known, the attributes are not
        there; they are not set to zero. `0, 0` is a real place in the
        Atlantic. A distance from it would be very large, with no error, and
        that would mean "you are never near enough", not "this is not
        known".
        """
        commute: dict[str, Any] = {"favorites": sorted(self.favorites)}
        coordinates = self.runtime.origin_coordinates
        if coordinates is not None:
            commute["origin_latitude"] = coordinates[0]
            commute["origin_longitude"] = coordinates[1]
        return commute

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the same attributes as the numbered departure sensors."""
        departure = self._next
        if departure is None:
            return self._commute
        return {
            **_details(departure, self.favorites, self.runtime.status.data),
            **self._commute,
        }


class ProgressSensor(NJTransitEntity, SensorEntity):
    """How many stops your favorite train is from your station.

    The board tells you when a train is *due*. Only the stop list tells you
    where the train *is now*. This is the difference between "the 7:33 is 4
    minutes late" and "the 7:33 has just left Summit, one stop away".

    Zero means that this station is the next stop: the train is between the
    last stop and here. ``None`` when the train has already gone past, is not
    running, or when no favorite train is near enough to follow.
    """

    _attr_native_unit_of_measurement = "stops"
    _attr_translation_key = "stops_away"

    def __init__(self, entry: NJTransitConfigEntry) -> None:
        """Initialize the sensor."""
        super().__init__(entry, "stops-away")
        # The largest delay seen on the trip that the sensor follows, and the
        # trip that it is for. The sensor keeps this value because the data
        # disappears during the trip. A stop shows as late only before the
        # train gets to it, and the stop list has no real departure times.
        # When a late stop changes to departed, the next stop is still in the
        # future, and an estimate from the current data only goes back to
        # "on time".
        #
        # This is most important on the longest part of the trip. Newark
        # Broad Street to New York Penn is 22 minutes of a morning trip with
        # no stop between them. So a train that got to Newark ten minutes
        # late would show an on-time arrival for all of the last part of the
        # trip. That is exactly when a rider decides if they can catch a
        # connection.
        self._peak_late: tuple[str, int] | None = None

    async def async_added_to_hass(self) -> None:
        """Also listen to the progress coordinator, which polls separately."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self.runtime.progress.async_add_listener(self._handle_progress_update)
        )

    @callback
    def _handle_progress_update(self) -> None:
        """Record the largest delay seen for the train, then write the state."""
        run = self.runtime.progress.data
        if run is None:
            self._peak_late = None
        else:
            observed = run.minutes_late(now_local())
            if observed is not None:
                train, peak = self._peak_late or (run.train_id, 0)
                if train != run.train_id:
                    peak = 0
                self._peak_late = (run.train_id, max(peak, observed))
        self._handle_coordinator_update()

    def _lateness(self, run: TrainRun, now: datetime) -> int | None:
        """Return the largest delay seen on this trip, or the delay seen now."""
        observed = run.minutes_late(now)
        if self._peak_late is None or self._peak_late[0] != run.train_id:
            return observed
        if observed is None:
            return None
        return max(observed, self._peak_late[1])

    @property
    def native_value(self) -> int | None:
        """Return how many stops the train is from this origin."""
        run = self.runtime.progress.data
        if run is None:
            return None
        return run.stops_until(self.runtime.origin)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return where the train is, and when it is due."""
        run = self.runtime.progress.data
        if run is None:
            return None

        now = now_local()
        last = run.last_departed
        upcoming = run.next_stop
        destination = self.runtime.destination
        late = self._lateness(run, now)
        due_origin = run.due_at(self.runtime.origin)
        due_destination = run.due_at(destination) if destination else None
        eta_destination = (
            due_destination + timedelta(minutes=late)
            if due_destination is not None and late is not None
            else None
        )
        to_destination = run.stops_until(destination) if destination else None

        # Whether the trip has started. The only data that shows this is that
        # the train has gone past the origin. When that happens, the
        # departure board has already removed the train, so the data below is
        # the only data about it that is left.
        on_board = (
            destination is not None
            and run.stops_until(self.runtime.origin) is None
            and to_destination is not None
        )

        return {
            "train_id": run.train_id,
            "last_departed": last.name if last else None,
            "next_stop": upcoming.name if upcoming else None,
            "due_at_origin": due_origin.isoformat() if due_origin else None,
            "due_at_destination": (
                due_destination.isoformat() if due_destination else None
            ),
            # The scheduled arrival plus the delay. The schedule alone is not
            # correct at exactly the time when riders want to know.
            "eta_at_destination": (
                eta_destination.isoformat() if eta_destination else None
            ),
            "minutes_late": late,
            "stops_to_destination": to_destination,
            "on_board": on_board,
            "stops_total": len(run.stops),
            "stops_remaining": [stop.name for stop in run.stops if not stop.departed],
        }


class DelaySensor(NJTransitEntity, SensorEntity):
    """How late the next usable train is."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_translation_key = "delay"

    def __init__(self, entry: NJTransitConfigEntry) -> None:
        """Initialize the sensor."""
        super().__init__(entry, "delay")

    @property
    def native_value(self) -> int | None:
        """Return minutes late.

        ``None`` when the board has no live data for this train yet. This is
        normal for departures more than about an hour away. A value of zero
        would say that the train is on time when nobody knows.
        """
        departures = self.departures
        if not departures:
            return None
        return departures[0].delay_minutes


class CrowdingSensor(NJTransitEntity, SensorEntity):
    """How full the next usable train is."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_translation_key = "crowding"

    def __init__(self, entry: NJTransitConfigEntry) -> None:
        """Initialize the sensor."""
        super().__init__(entry, "crowding")
        # Set here and not as a class attribute. SensorEntity declares this
        # as an instance variable, so a ClassVar override fails mypy.
        self._attr_options = [level.value for level in CrowdLevel]

    @property
    def native_value(self) -> str | None:
        """Return the most crowded level of all the cars in the train."""
        departures = self.departures
        if not departures:
            return None
        return departures[0].crowding.value

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the crowding for each part of the train."""
        departures = self.departures
        if not departures or not departures[0].cars:
            return None

        by_position: dict[str, list[str]] = {}
        for car in departures[0].cars:
            by_position.setdefault(car.position.casefold(), []).append(car.level.value)
        return {"positions": by_position}


class AlertSensor(NJTransitEntity, SensorEntity):
    """Service alerts for the lines that this commute uses.

    Live problems and planned advisories are separate entities, because you
    react to them differently: for one you leave now, and for the other you
    remember it for next weekend.
    """

    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, entry: NJTransitConfigEntry, *, advisories: bool) -> None:
        """Initialize the sensor."""
        super().__init__(entry, "advisories" if advisories else "alerts")
        self._advisories = advisories
        self._attr_translation_key = "advisories" if advisories else "alerts"
        self._attr_native_unit_of_measurement = "advisories" if advisories else "alerts"

    @property
    def available(self) -> bool:
        """Return whether both the departure board and the alert feed work."""
        return super().available and self.runtime.status.last_update_success

    async def async_added_to_hass(self) -> None:
        """Also listen to the status feed, which is a different coordinator."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self.runtime.status.async_add_listener(self._handle_status_update)
        )

    @callback
    def _handle_status_update(self) -> None:
        """Update the state when the alert feed changes."""
        self.async_write_ha_state()

    @property
    def _line_codes(self) -> frozenset[str]:
        """Return the alert feed codes for the lines of this commute.

        If the result is empty, the code could not find a line, and the
        sensor reports all rail alerts. This is on purpose. A missed delay
        alert is worse than an extra alert, and the line names in the feeds
        do not match correctly.
        """
        board = self.coordinator.data
        if board is None:
            return frozenset()

        static = self.runtime.static.data
        lines = static.lines if static else ()
        return alert_line_codes(
            {departure.line for departure in board.departures}, lines
        )

    def _matching(self) -> list[SystemAlert]:
        """Return the alerts for this commute."""
        codes = self._line_codes
        return [
            alert
            for alert in self.runtime.status.data or ()
            if alert.service == RAIL_SERVICE
            and alert.is_advisory is self._advisories
            and (not codes or alert.line_abbreviation in codes)
        ]

    @property
    def native_value(self) -> int:
        """Return the number of alerts now."""
        return len(self._matching())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the alert text, and the trains of this commute that it names."""
        matching = self._matching()
        named = {train_id for alert in matching for train_id in alert.train_ids}
        board = self.coordinator.data
        # Change both sets to upper case before the intersection, as the
        # favorite matching does. `extract_train_ids` changes the alert IDs.
        # This code changes the board IDs, because nothing makes sure that
        # the two feeds use the same case.
        ours = (
            {departure.train_id.upper() for departure in board.departures}
            if board
            else set()
        )

        return {
            "messages": [alert.message for alert in matching],
            "urls": [alert.url for alert in matching if alert.url],
            "lines": sorted({alert.line_abbreviation for alert in matching}),
            "train_ids": sorted(named),
            "affects_my_trains": sorted(named & ours),
        }
