"""Single changes that happen to a train.

The binary sensor answers "does my commute have a problem now?". That is a
state. It cannot say "one more train has a problem, and there was already a
problem". So each automation that uses it must compare the `reasons`
attribute itself to find what is new.

An event entity is correct for this. It also reports one useful change that
the board gives and that no other entity shows: a change of track. This
usually occurs a few minutes before departure, while you wait on the wrong
platform.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from homeassistant.components.event import EventEntity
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

EVENT_CANCELLED = "cancelled"
EVENT_DELAYED = "delayed"
EVENT_TRACK_CHANGED = "track_changed"
EVENT_ALERTED = "alerted"
EVENT_LINE_CANCELLATION = "line_cancellation"
EVENT_TRACK_OVERDUE = "track_overdue"

# A cancelled train that leaves this much time or less before one of your
# trains probably has an effect on your train. The value is long enough to
# include the train just before yours, and short enough to exclude a
# cancellation an hour earlier that is not related.
KNOCK_ON_LEAD = timedelta(minutes=30)

# The time before departure after which a missing track is not normal, and
# the user must know about it.
#
# We measured this two times. Over 236 track postings at New York Penn, NJ
# Transit shows a track a median of 8.8 minutes before departure, with Q1 7.9
# and Q3 9.7. The middle half of the values (the interquartile range) is
# inside 1.9 minutes.
#
# The value is six minutes, not eight. Eight came from an early sample of 125
# values, which gave a spread of 0.2 minutes. With that spread, eight minutes
# was the slowest tenth. With the real spread, it is the slowest *quarter*,
# and that is too frequent to be useful. The p10 is 5.7 minutes, so six is
# where the slowest tenth starts.
#
# Before you make the value smaller or larger, remember that each direction
# has a different cost. If the value is too large, the event fires too often
# and users ignore it. If it is too small, the event fires so rarely that
# users do not learn to trust it.
#
# The values above do not include Amtrak. Amtrak data would make this
# threshold wrong: Amtrak shows the track at a median of 13 minutes, but for
# 16% of trains it shows the track only in the minute of departure. For NJ
# Transit, this is 1%.
TRACK_OVERDUE_LEAD = timedelta(minutes=6)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NJTransitConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the train event entity for a commute."""
    async_add_entities([TrainEvent(entry)])


@dataclass(frozen=True)
class _Seen:
    """The last known facts about a train, so that the code can find a change."""

    cancelled: bool
    track: str | None
    over_threshold: bool
    alerted: bool
    # This field has a default, so that when we add a fact here, each place
    # that makes a snapshot does not have to give all the other facts. Both
    # places in the integration code give this value explicitly.
    track_overdue: bool = False


class TrainEvent(NJTransitEntity, EventEntity):
    """Fires when something changes for a train on this commute.

    It fires only when something *changes*. A train that is already
    cancelled does not fire again at each poll. Nothing fires at the first
    update after a restart, because there is no earlier state to compare
    with. If a restart at 3 a.m. repeated all of the morning's problems, that
    would be the problem that this entity must remove from automations, not
    add.
    """

    _attr_translation_key = "train"

    def __init__(self, entry: NJTransitConfigEntry) -> None:
        """Initialize the entity."""
        super().__init__(entry, "train-event")
        # Set here and not as a class attribute. EventEntity declares this as
        # an instance variable, so a list on the class causes a RUF012 error.
        self._attr_event_types = [
            EVENT_CANCELLED,
            EVENT_DELAYED,
            EVENT_TRACK_CHANGED,
            EVENT_ALERTED,
            EVENT_LINE_CANCELLATION,
            EVENT_TRACK_OVERDUE,
        ]
        self._threshold = int(
            entry.options.get(CONF_DELAY_THRESHOLD, DEFAULT_DELAY_THRESHOLD)
        )
        self._lookahead = timedelta(
            minutes=int(entry.options.get(CONF_LOOKAHEAD, DEFAULT_LOOKAHEAD))
        )
        self._seen: dict[str, _Seen] | None = None

    async def async_added_to_hass(self) -> None:
        """Record the first state, and also listen to the alert feed."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self.runtime.status.async_add_listener(self._handle_coordinator_update)
        )

        # Record the state at startup, and fire no events for it. The
        # coordinator does not call the update handler when the entity is
        # first added. Without this code, the first poll after startup would
        # have nothing to compare with. It would then ignore, with no warning,
        # a cancellation that occurred one minute after Home Assistant
        # started.
        alerted = self._alerted_trains()
        publishes = self._publishes_tracks()
        self._seen = {
            departure.train_id: self._snapshot(departure, alerted, publishes=publishes)
            for departure, _ in self._watched()
        }

    def _upcoming(self) -> list[Departure]:
        """Return the departures of this commute in the lookahead period."""
        horizon = now_local() + self._lookahead
        return [
            departure for departure in self.departures if departure.scheduled <= horizon
        ]

    def _watched(self) -> list[tuple[Departure, str | None]]:
        """Return the departures to watch, and the reason for each.

        This is your trains, and also the trains on the same line from the
        same station that you *cannot* use. The second group is the reason
        for this function. The integration already reports a train that you
        could have taken when it has a problem. But when a train that you
        could not take is cancelled, its stops and passengers often move to
        your train.

        The integration gets the board for each station, not for each
        commute, so it already has these rows. The destination filter usually
        removes them. This needs no extra request, and you do not have to set
        up a second commute.
        """
        ours = self._upcoming()
        watched: list[tuple[Departure, str | None]] = [(d, None) for d in ours]

        board = self.coordinator.data
        if board is None or not ours:
            return watched

        our_ids = {departure.train_id for departure in ours}
        our_lines = {departure.line for departure in ours if departure.line}

        for departure in board.departures:
            if departure.train_id in our_ids or departure.line not in our_lines:
                continue
            # Only a train that runs before yours can move its stops to your
            # train. A train after yours cannot have an effect on a train
            # that has already left.
            affected = next(
                (
                    mine.train_id
                    for mine in ours
                    if timedelta()
                    <= mine.scheduled - departure.scheduled
                    <= KNOCK_ON_LEAD
                ),
                None,
            )
            if affected is not None:
                watched.append((departure, affected))
        return watched

    def _publishes_tracks(self) -> bool:
        """Return whether this station shows tracks for any train now.

        Without this check, a station that never shows tracks, or a feed that
        stops sending the field, would report all trains as overdue. The event
        means "this train is late to get a track *while other trains get
        theirs*". That has a meaning only where other trains get tracks.
        """
        board = self.coordinator.data
        if board is None:
            return False
        return any(departure.track for departure in board.departures)

    def _alerted_trains(self) -> frozenset[str]:
        """Return the trains that a live alert names, and ignore advisories."""
        alerts: tuple[SystemAlert, ...] = tuple(
            alert for alert in self.runtime.status.data or () if not alert.is_advisory
        )
        return frozenset(train_id for alert in alerts for train_id in alert.train_ids)

    def _snapshot(
        self, departure: Departure, alerted: frozenset[str], *, publishes: bool
    ) -> _Seen:
        """Return the facts about a departure that the code compares."""
        delay = departure.delay_minutes
        cancelled = departure.status is TrainStatus.CANCELLED
        return _Seen(
            cancelled=cancelled,
            track=departure.track,
            # True when the delay is at or above the threshold, not when the
            # train is late by any amount. A change from 1 to 2 minutes late
            # is not an event. `None` means that there is no live data yet,
            # which is not the same as on time.
            over_threshold=delay is not None and delay >= self._threshold,
            alerted=departure.train_id.upper() in alerted,
            # A cancelled train will not get a track. The user already knows
            # that it is cancelled, so this event would add nothing.
            track_overdue=(
                publishes
                and not cancelled
                and departure.track is None
                and departure.scheduled - now_local() <= TRACK_OVERDUE_LEAD
            ),
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        """Compare this poll with the last one, and fire events for changes."""
        alerted = self._alerted_trains()
        publishes = self._publishes_tracks()
        current = {
            departure.train_id: (
                departure,
                self._snapshot(departure, alerted, publishes=publishes),
                affects,
            )
            for departure, affects in self._watched()
        }
        previous = self._seen
        # Save the new state first. Then, if an exception occurs in the loop,
        # the next poll does not fire again all the events that this poll
        # fired.
        self._seen = {train_id: seen for train_id, (_, seen, _) in current.items()}

        if previous is not None:
            for train_id, (departure, seen, affects) in current.items():
                was = previous.get(train_id)
                if was is None:
                    # A train that comes into the lookahead period is not an
                    # event; only the time changed. Only its later changes
                    # are events.
                    continue
                if affects is None:
                    self._fire_changes(departure, was, seen)
                elif seen.cancelled and not was.cancelled:
                    # For a train that is not yours, only a cancellation has
                    # an effect on you. Ignore all other changes.
                    self._fire(
                        EVENT_LINE_CANCELLATION, departure, affects_train=affects
                    )

        super()._handle_coordinator_update()

    def _fire_changes(self, departure: Departure, was: _Seen, now: _Seen) -> None:
        """Fire one event for each fact that became true."""
        if now.cancelled and not was.cancelled:
            self._fire(EVENT_CANCELLED, departure)

        # The first track is not a change, because before it the board had no
        # track. The user must know when the train moves to a different track
        # after the board showed one.
        if was.track is not None and now.track is not None and was.track != now.track:
            self._fire(EVENT_TRACK_CHANGED, departure, previous_track=was.track)

        # The cancellation is the worse problem, and the user already knows
        # about it. "Also late" would add nothing.
        if now.over_threshold and not was.over_threshold and not now.cancelled:
            self._fire(EVENT_DELAYED, departure)

        if now.alerted and not was.alerted:
            self._fire(EVENT_ALERTED, departure)

        # The board shows no problem yet. That is why this event exists. The
        # track is not there when it should be, and a regular rider sees this
        # as a problem before any announcement. We measured this over 30
        # days at Penn (October and November 2026). Usually it only repeats a
        # delay that the board already shows. Of the trains that were still on
        # time when their track was late, 4 of 195 later became 5 or more
        # minutes late or were cancelled. Of the trains whose track was on
        # time, 15 of 3,515 did. The difference is real, but the warning is
        # weak (SPEC §7.3).
        if now.track_overdue and not was.track_overdue:
            self._fire(
                EVENT_TRACK_OVERDUE,
                departure,
                expected_by_minutes=int(TRACK_OVERDUE_LEAD.total_seconds() // 60),
            )

    def _fire(self, event_type: str, departure: Departure, **extra: Any) -> None:
        """Fire one event with enough data that an automation needs no lookup."""
        self._trigger_event(
            event_type,
            {
                "train_id": departure.train_id,
                "scheduled": departure.scheduled.isoformat(),
                "destination": departure.destination,
                "track": departure.track,
                "status_text": departure.status_text,
                "delay_minutes": departure.delay_minutes,
                **extra,
            },
        )
        self.async_write_ha_state()
