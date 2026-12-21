"""Shared entity code for the NJ Transit integration."""

from __future__ import annotations

import re
from collections.abc import Iterable

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api.models import Departure, DepartureBoard
from .const import CONF_FAVORITE_TRAINS, DOMAIN
from .coordinator import (
    DepartureCoordinator,
    EntryRuntime,
    NJTransitConfigEntry,
    RouteData,
)

# Words that are in so many station names that they do not help to identify
# a station. Without this list, "Newark Penn Station" and "New York Penn
# Station" would match on "penn".
_NOISE_WORDS = frozenset({"station", "terminal", "penn", "the", "rail", "nj"})

_WORD_RE = re.compile(r"[a-z0-9]+")


def _significant_words(name: str) -> frozenset[str]:
    """Return the words in a station name that identify the station.

    Board labels are short forms of the official names (``New York -SEC``
    for ``New York Penn Station``). So the code compares shared words, not
    substrings.
    """
    return frozenset(_WORD_RE.findall(name.casefold())) - _NOISE_WORDS


def usable_departures(
    board: DepartureBoard | None,
    route: RouteData | None,
    destination: str | None,
) -> list[Departure]:
    """Return the departures that go to the destination of this commute.

    There are two tests. A departure counts if **one or both** pass:

    1. Its train is in the set from the trip planner. This finds trips with a
       change of train, for example a Gladstone train to Summit with a
       connection. The board label of that train is ``Summit``, so a label
       match alone would remove it.
    2. Its destination label has an important word in common with the
       configured destination. Board labels are short forms (``New York
       -SEC`` for ``New York Penn Station``), so an equality test or a
       substring test does not work.

    **Both tests are necessary.** If the code used only the planner set and
    did not check the label, it would remove real trains with no warning
    when that set is old, not complete, or from before a timetable change.
    "Removes a cancelled train with no warning" is exactly the problem that
    this integration must prevent. The recorded disruption shows this: train
    6320 has the label ``New York`` and is cancelled, but one planner page
    gives only four trains, and 6320 is not one of them.

    Neither test is complete, so neither test can reject a train alone. If
    there is no destination, all departures count.
    """
    if board is None:
        return []

    train_ids = route.train_ids if route is not None else frozenset()
    wanted = _significant_words(destination) if destination else frozenset()

    if not train_ids and not wanted:
        return list(board.departures)

    return [
        departure
        for departure in board.departures
        if departure.train_id in train_ids
        or (wanted & _significant_words(departure.destination))
    ]


def normalize_train_ids(values: Iterable[str] | None) -> frozenset[str]:
    """Return train IDs in the same form as the board.

    Train IDs are strings, not numbers. Trenton's board has Amtrak trains
    such as ``A79``. So this function changes the IDs to upper case and
    removes spaces, and does not change them to int. It removes empty
    entries. An empty row in the options form means that the user pressed
    "add" and then changed their mind. It does not mean "match all trains".
    """
    return frozenset(
        cleaned for value in values or () if (cleaned := str(value).strip().upper())
    )


class NJTransitEntity(CoordinatorEntity[DepartureCoordinator]):
    """Base class for the entities of one commute."""

    _attr_has_entity_name = True

    def __init__(self, entry: NJTransitConfigEntry, key: str) -> None:
        """Initialize the entity."""
        super().__init__(entry.runtime_data.board)
        self.runtime: EntryRuntime = entry.runtime_data
        self._entry = entry
        self._attr_unique_id = f"{entry.unique_id}-{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="NJ Transit",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://www.njtransit.com/dv-to",
        )

    @property
    def favorites(self) -> frozenset[str]:
        """Return the configured favorite train IDs.

        The entity reads them each time, and does not keep a copy from when
        it was made. So a change does not need an entry reload. A reload would
        remove all entities and request all trip planner pages again, for an
        option that no coordinator uses.
        """
        return normalize_train_ids(self._entry.options.get(CONF_FAVORITE_TRAINS))

    @property
    def departures(self) -> list[Departure]:
        """Return the departures for this commute."""
        return usable_departures(
            self.coordinator.data,
            self.runtime.route.data,
            self.runtime.destination,
        )
