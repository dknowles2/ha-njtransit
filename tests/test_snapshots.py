"""Snapshot tests for all entities that this integration makes.

The tests for each platform check specific behavior. These check *all* of the
output at one time: entity IDs, names, device classes, units, and all
attribute values, from the recorded disruption data.

They find the changes that the behavior tests do not find: an entity that
disappears with no error, an attribute with a new name, a unit that changes.
In a Home Assistant integration, these changes break a user's automation, and
no other test fails.

Update the snapshots only when you intend to, never only to make tests pass:

    uv run pytest tests/test_snapshots.py --snapshot-update
"""

from __future__ import annotations

from datetime import datetime

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.syrupy import (
    HomeAssistantSnapshotExtension,
)
from pytest_homeassistant.test_util.aiohttp import (
    AiohttpClientMocker,
)
from syrupy.assertion import SnapshotAssertion

from custom_components.njtransit.api.parsing import TZ
from custom_components.njtransit.const import DOMAIN

from .conftest import install_api_mock
from .test_init import HOBOKEN, make_entry, setup_entry

CAPTURED_AT = datetime(2026, 8, 3, 8, 20, tzinfo=TZ)


@pytest.fixture(name="snapshot")
def snapshot_fixture(snapshot: SnapshotAssertion) -> SnapshotAssertion:
    """Set the snapshot extension here. Do not use the default one.

    Both syrupy and pytest-homeassistant register a `snapshot` fixture. The
    one that is used depends on the order in which plugins load, and this
    order is not the same on all systems. On a local computer, syrupy loaded
    first, so Home Assistant's fixture was used and wrote to
    `tests/snapshots/`. In CI, syrupy loaded last, so its own fixture was used,
    looked in `tests/__snapshots__/`, and reported all snapshots as missing.

    When we request the extension explicitly, the directory and the
    serializer are always the same. Without this, the tests pass on a laptop
    and fail in CI, and the error does not show the real cause.
    """
    return snapshot.use_extension(HomeAssistantSnapshotExtension)


@pytest.fixture(name="at_capture_time", autouse=True)
async def at_capture_time_fixture(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Freeze the clock, and set Home Assistant to the time zone of NJ Transit.

    Departure sensors have timestamps that are calculated from "now". Without
    the frozen clock, all snapshots change at each run.

    The time zone makes the file easier to read. Home Assistant shows calendar
    times in its configured time zone, which is US/Pacific in tests. If not
    changed, snapshots would show a New Jersey train that leaves at 06:30 when
    it leaves at 09:30. Each person who opened the file would think that it is
    a bug.
    """
    await hass.config.async_set_time_zone("America/New_York")
    freezer.move_to(CAPTURED_AT)


def entity_states(hass: HomeAssistant) -> dict[str, dict[str, object]]:
    """Return all entities that this integration made, always in the same order."""
    registry = er.async_get(hass)
    entries = [
        entry for entry in registry.entities.values() if entry.platform == DOMAIN
    ]

    states: dict[str, dict[str, object]] = {}
    for entry in sorted(entries, key=lambda entry: entry.entity_id):
        state = hass.states.get(entry.entity_id)
        if state is None:
            states[entry.entity_id] = {"state": "<missing>"}
            continue
        states[entry.entity_id] = {
            "state": state.state,
            "attributes": dict(sorted(state.attributes.items())),
            "unique_id": entry.unique_id,
        }
    return states


async def test_all_entities(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    snapshot: SnapshotAssertion,
) -> None:
    """All entities for a commute, with the recorded disruption data."""
    install_api_mock(aioclient_mock)
    await setup_entry(hass, make_entry())

    assert entity_states(hass) == snapshot


async def test_entities_without_a_destination(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    snapshot: SnapshotAssertion,
) -> None:
    """A commute with no destination gets no calendar and a board with no filter."""
    install_api_mock(aioclient_mock)
    await setup_entry(hass, make_entry(destination=None))

    assert entity_states(hass) == snapshot


async def test_two_commutes_from_one_origin(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    snapshot: SnapshotAssertion,
) -> None:
    """Each commute gets its own full set of entities.

    They use the same departure board poll. Because of this, they must not
    share entities or have the same unique IDs.
    """
    install_api_mock(aioclient_mock)
    await setup_entry(hass, make_entry())
    await setup_entry(hass, make_entry(destination=HOBOKEN, destination_id="HB"))

    assert entity_states(hass) == snapshot
