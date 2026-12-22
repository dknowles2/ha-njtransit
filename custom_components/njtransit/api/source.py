"""The interface that each data source gives to the integration.

There are two sources. :class:`~.client.NJTransitClient` uses the private
GraphQL endpoint of njtransit.com, with no account.
:class:`~.raildata.RailDataClient` uses the RailData API, which needs a
registered developer account. All code above this layer (coordinators,
entities, the card, the blueprints) sees only the models in :mod:`.models`.
So that code does not know which source gives the data, and it does not need
to know.

This is a :class:`~typing.Protocol` and not a base class, because the two
clients share no transport, no error handling and no parsing. They have only
the questions that they answer in common.
"""

from __future__ import annotations

from datetime import date
from typing import Protocol

from .models import (
    DepartureBoard,
    RailLine,
    ScheduledTrip,
    Station,
    SystemAlert,
    TrainRun,
)


class RailSource(Protocol):
    """The requests that the integration makes to a data source."""

    async def system_status(self) -> tuple[SystemAlert, ...]:
        """Return all service alerts now."""

    async def departures(self, station: str) -> DepartureBoard:
        """Return the departure board of a station.

        :param station: A title from :meth:`stations`.
        :raise NJTransitNotFoundError: The source did not know the station.
        """

    async def stations(self) -> tuple[Station, ...]:
        """Return the station list. It can have extra rows for the same station."""

    async def train_lines(self) -> tuple[RailLine, ...]:
        """Return all rail lines, with the line codes of the alert feed."""

    async def train_run(self, train: str) -> TrainRun:
        """Return where a train is on its route.

        :raise NJTransitNotFoundError: The train does not run today.
        """

    async def scheduled_trips(
        self,
        origin: str,
        destination: str,
        on: date | None = None,
    ) -> tuple[ScheduledTrip, ...]:
        """Return all scheduled trips between two stations on one day.

        :raise NJTransitNotFoundError: There are no trips.
        """
