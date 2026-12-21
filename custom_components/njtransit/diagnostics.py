"""Diagnostics for the NJ Transit integration.

The data here is not personal: it is public departure boards and service
alerts. But an entry on the RailData source holds the username and password
of an account. So this module never shows all of the entry's data, only
specified fields.

We chose the contents for the problems that users really have. The
integration uses an endpoint that is not documented, and four different sets
of names. So the question is almost always "which names did not match", and
the full response alone does not answer it.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .account import is_account_entry
from .api.parsing import alert_line_codes, now_local
from .coordinator import NJTransitConfigEntry, store_for
from .entity import usable_departures
from .sources import source_of


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: ConfigEntry,
) -> dict[str, Any]:
    """Return diagnostics for a config entry: a commute or an account."""
    if is_account_entry(entry):
        return _account_diagnostics(hass, entry)
    return _commute_diagnostics(entry)


def _account_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    """Return diagnostics for a RailData account.

    Never show the username or password. Show only that the entry exists,
    how many commutes refer to it, and if its shared client works.
    """
    runtime = getattr(entry, "runtime_data", None)
    store = store_for(hass, runtime.store_key) if runtime is not None else None
    return {
        "config": {"entry_type": "account"},
        "commutes_using_this_account": len(store.users) - 1 if store else 0,
        "generated_at": now_local().isoformat(),
    }


def _commute_diagnostics(entry: NJTransitConfigEntry) -> dict[str, Any]:
    """Return diagnostics for a commute."""
    runtime = entry.runtime_data
    board = runtime.board.data
    route = runtime.route.data
    static = runtime.static.data
    alerts = runtime.status.data or ()

    usable = usable_departures(board, route, runtime.destination)
    board_lines = {departure.line for departure in board.departures} if board else set()

    return {
        "config": {
            "origin": runtime.origin,
            "destination": runtime.destination,
            "source": source_of(entry),
            "options": dict(entry.options),
        },
        "coordinators": {
            "board": _coordinator_state(runtime.board),
            "status": _coordinator_state(runtime.status),
            "static": _coordinator_state(runtime.static),
            "route": _coordinator_state(runtime.route),
        },
        # The destination filter is the most common cause of "why is my
        # sensor empty". Show the trains that it found and the trains that it
        # kept.
        "filter": {
            "resolved_train_ids": sorted(route.train_ids) if route else [],
            "resolution_complete": route.complete if route else None,
            "scheduled_trips": len(route.trips) if route else 0,
            "board_departures": len(board.departures) if board else 0,
            "usable_departures": [departure.train_id for departure in usable],
        },
        # Four sets of names give these lines different names. If they do
        # not match, alerts are missing or are for the wrong line.
        "lines": {
            "board_titles": sorted(board_lines),
            "resolved_alert_codes": sorted(
                alert_line_codes(board_lines, static.lines if static else ())
            ),
            "known_lines": (
                [line.abbreviation for line in static.lines] if static else []
            ),
            "alert_codes_seen": sorted({alert.line_abbreviation for alert in alerts}),
        },
        "board": _board(board),
        "alerts": [
            asdict(alert) | {"train_ids": sorted(alert.train_ids)} for alert in alerts
        ],
        "generated_at": now_local().isoformat(),
    }


def _coordinator_state(coordinator: Any) -> dict[str, Any]:
    """Return if a coordinator works, and how often it polls."""
    interval = coordinator.update_interval
    return {
        "last_update_success": coordinator.last_update_success,
        "has_data": coordinator.data is not None,
        "update_interval_seconds": interval.total_seconds() if interval else None,
    }


def _board(board: Any) -> dict[str, Any] | None:
    """Return the parsed board, with datetimes changed to strings."""
    if board is None:
        return None

    return {
        "station": board.station,
        "banner_message": board.banner_message,
        "fullscreen_message": board.fullscreen_message,
        "departures": [
            asdict(departure) | {"scheduled": departure.scheduled.isoformat()}
            for departure in board.departures
        ],
    }
