"""Scheduled departures as a calendar.

The data comes from the paged trip planner, which gives only timetable data
and no live data. So the calendar shows the trains that are *scheduled* to
run, and a cancelled train still shows as an event. For departures that are
on the live board, the summary shows a cancellation. That is all of the live
data that is available.
"""

from __future__ import annotations

from datetime import date, datetime

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api.models import ScheduledTrip, TrainStatus
from .api.parsing import now_local
from .coordinator import NJTransitConfigEntry
from .entity import NJTransitEntity

CANCELLED_PREFIX = "CANCELLED — "


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NJTransitConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the calendar for a commute."""
    if entry.runtime_data.destination:
        async_add_entities([DepartureCalendar(entry)])


class DepartureCalendar(NJTransitEntity, CalendarEntity):
    """Timetabled departures for one commute."""

    _attr_translation_key = "departures"

    def __init__(self, entry: NJTransitConfigEntry) -> None:
        """Initialize the calendar."""
        super().__init__(entry, "calendar")
        self._destination = entry.runtime_data.destination or ""

    async def async_added_to_hass(self) -> None:
        """Also listen to the schedule, which is a different coordinator."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self.runtime.route.async_add_listener(self.async_write_ha_state)
        )

    @property
    def _trips(self) -> tuple[ScheduledTrip, ...]:
        """Return the timetable for this commute."""
        route = self.runtime.route.data
        return route.trips if route else ()

    def _cancelled_trains(self) -> frozenset[tuple[date, str]]:
        """Return the trains that the live board shows as cancelled now.

        The key is ``(service_date, train_id)``, so a train cancelled today
        does not also make tomorrow's train with the same number cancelled.
        This covers only the board's period, about the next two hours. After
        that, there is no live data to use.
        """
        board = self.coordinator.data
        if board is None:
            return frozenset()
        return frozenset(
            (departure.scheduled.date(), departure.train_id)
            for departure in board.departures
            if departure.status is TrainStatus.CANCELLED
        )

    def _event_for(
        self, trip: ScheduledTrip, cancelled: frozenset[tuple[date, str]]
    ) -> CalendarEvent:
        """Make a calendar event for one scheduled trip."""
        summary = f"Train {trip.train_id} to {self._destination}"
        if (trip.departure.date(), trip.train_id) in cancelled:
            summary = f"{CANCELLED_PREFIX}{summary}"

        description = (
            f"Scheduled journey time {trip.duration}." if trip.duration else ""
        )
        if trip.has_transfer:
            changes = " then ".join(trip.train_ids)
            description = f"{description} Change trains: {changes}.".strip()

        return CalendarEvent(
            start=trip.departure,
            end=trip.arrival,
            summary=summary,
            description=description or None,
            location=self.runtime.origin,
            # This does not change after an update. So subscribers do not see
            # all events disappear and come back each day.
            uid=f"{self.unique_id}-{trip.departure.date().isoformat()}-{trip.train_id}",
        )

    @property
    def event(self) -> CalendarEvent | None:
        """Return the next departure as an event."""
        now = now_local()
        cancelled = self._cancelled_trains()
        for trip in self._trips:
            if trip.arrival >= now:
                return self._event_for(trip, cancelled)
        return None

    async def async_get_events(
        self,
        hass: HomeAssistant,
        start_date: datetime,
        end_date: datetime,
    ) -> list[CalendarEvent]:
        """Return the events in a date range.

        The integration gets only today and tomorrow, so a month view shows
        only those two days. This is a real limit, and it comes from the API:
        the trip planner gives three trips for each call, so a full month
        would need about 700 requests.
        """
        cancelled = self._cancelled_trains()
        return [
            self._event_for(trip, cancelled)
            for trip in self._trips
            if trip.departure < end_date and trip.arrival > start_date
        ]
