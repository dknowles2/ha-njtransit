"""Serve the Lovelace card that is part of the integration.

Registration is two lines, and you see a failure of either one only when you
open a dashboard: a card that never loads looks the same as a card with a
wrong configuration. The important case is the second commute. It is an error
to register one static path two times, and a simple first version of this
code registers it for each entry.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any

import pytest
from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant.test_util.aiohttp import (
    AiohttpClientMocker,
)

from custom_components.njtransit.event import TRACK_OVERDUE_LEAD
from custom_components.njtransit.frontend import (
    URL,
    async_register_card,
    bundle_path,
)

from .conftest import install_api_mock
from .test_init import NY_PENN, SHORT_HILLS, make_entry, setup_entry

CARD_SOURCE = Path(__file__).resolve().parent.parent / "frontend/src/pills.ts"


async def test_the_card_is_served_and_asked_for(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """It is not enough to register the path. The frontend must also be told."""
    install_api_mock(aioclient_mock)

    await setup_entry(hass, make_entry())

    assert URL in hass.data[DATA_EXTRA_MODULE_URL].urls


async def test_a_second_commute_does_not_register_it_again(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """One card, for any number of commutes.

    If you register the same static path two times, it raises an error, and
    the whole second entry fails. A user who adds an evening commute would
    lose the morning one.
    """
    install_api_mock(aioclient_mock)

    await setup_entry(hass, make_entry())
    inbound = make_entry(
        origin=NY_PENN,
        origin_id="NY",
        destination=SHORT_HILLS,
        destination_id="RT",
    )
    await setup_entry(hass, inbound)

    assert inbound.state is ConfigEntryState.LOADED, "the second commute failed"
    assert URL in hass.data[DATA_EXTRA_MODULE_URL].urls


async def test_two_commutes_racing_claim_the_card_once(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A bug that this file already had a test for, but the test did not find.

    `test_a_second_commute_does_not_register_it_again` sets up its entries
    one after the other, so it never tested the only case that fails. Home
    Assistant sets up the entries of a domain *at the same time*. The code
    checked the flag, waited for a file stat, and only then set the flag. So
    both commutes found no flag, both registered, and the second raised

        RuntimeError: Added route will never be executed, method GET is
        already registered

    and the whole second commute failed because of a card. Release 2026.8.11
    had this bug, and it broke the evening commute for all users with two.

    This calls the function directly, and does not set up two entries. Two
    entries make two calls at the same time, and the coordinators have no
    part in the failure.
    """
    assert await async_setup_component(hass, "frontend", {})

    # This test can fail only because it forces a suspension. The first
    # version of this test did not. The test harness runs executor jobs
    # directly, so an await on one never yields. A plain gather runs all of
    # the first call, and the second call finds the flag already set. So the
    # test passed with the bug. A real file system stat suspends.
    #
    # `test_concurrent_setup_still_shares_one_store` needs the same method for
    # the same reason, and its comment says so. If we had read it first, we
    # would not have released the bug.
    original = hass.async_add_executor_job

    async def yielding(target: Any, *args: Any) -> Any:
        await asyncio.sleep(0)
        return await original(target, *args)

    monkeypatch.setattr(hass, "async_add_executor_job", yielding)

    outcomes = await asyncio.gather(
        async_register_card(hass),
        async_register_card(hass),
        return_exceptions=True,
    )

    assert [o for o in outcomes if isinstance(o, Exception)] == []
    assert URL in hass.data[DATA_EXTRA_MODULE_URL].urls


async def test_a_missing_bundle_does_not_stop_the_integration(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A source checkout with no build still gets its sensors.

    To serve a path that does not exist would be worse: aiohttp raises an
    error at registration, so the whole entry fails because of a card.
    """
    install_api_mock(aioclient_mock)
    monkeypatch.setattr(
        "custom_components.njtransit.frontend.bundle_path",
        lambda: Path("/nonexistent/njtransit-card.js"),
    )

    entry = make_entry()
    await setup_entry(hass, entry)

    assert entry.runtime_data is not None
    assert URL not in hass.data[DATA_EXTRA_MODULE_URL].urls

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert URL not in hass.data[DATA_EXTRA_MODULE_URL].urls


async def test_card_unregisters_on_last_commute_unload_and_re_registers_on_reload(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """The extra JS URL is removed only when the last commute unloads, and restored on reload."""
    install_api_mock(aioclient_mock)

    outbound = make_entry()
    inbound = make_entry(
        origin=NY_PENN,
        origin_id="NY",
        destination=SHORT_HILLS,
        destination_id="RT",
    )
    await setup_entry(hass, outbound)
    await setup_entry(hass, inbound)
    assert URL in hass.data[DATA_EXTRA_MODULE_URL].urls

    # Unloading one commute keeps the card registered for the remaining commute.
    assert await hass.config_entries.async_unload(outbound.entry_id)
    assert URL in hass.data[DATA_EXTRA_MODULE_URL].urls

    # Unloading the last commute removes the extra JS URL.
    assert await hass.config_entries.async_unload(inbound.entry_id)
    assert URL not in hass.data[DATA_EXTRA_MODULE_URL].urls

    # Reloading restores the extra JS URL without re-registering the static path.
    assert await hass.config_entries.async_setup(inbound.entry_id)
    await hass.async_block_till_done()
    assert URL in hass.data[DATA_EXTRA_MODULE_URL].urls


def test_the_built_card_is_committed() -> None:
    """HACS copies files and runs nothing, so the bundle must be in the tree.

    If you delete it, no Python code is affected. That is why this test is
    here, and the frontend job does not do it.
    """
    path = bundle_path()

    assert path.is_file(), f"{path} is missing -- run `npm run build` in frontend/"
    assert "njtransit-departures" in path.read_text()


def test_the_cards_overdue_threshold_matches_the_integration() -> None:
    """The card's red "Track overdue" pill shows `track_overdue`.

    Nothing else connects the two numbers, and this one has already changed
    one time: from 8 to 6, by hand, in five places. A card that does not
    agree with the event that it shows is worse than no card and no event.
    The test reads the source, not the built bundle, because after
    minification the constant is inline and cannot be found. The frontend
    job builds again and compares, and that finds an old build.
    """
    found = re.search(r"TRACK_OVERDUE_MINUTES = (\d+)", CARD_SOURCE.read_text())

    assert found is not None, "the card no longer names its threshold"
    assert int(found.group(1)) == int(TRACK_OVERDUE_LEAD.total_seconds() // 60)
