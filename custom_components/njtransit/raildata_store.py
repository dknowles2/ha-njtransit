"""Storage for the RailData client, in Home Assistant storage.

The client must not import Home Assistant (SPEC 4.1). So the client declares
what it needs as :class:`~.api.raildata.RailDataStore`, and this module gives
it. There is one file for each account. Two commutes with the same
credentials share a token and each station-day that either of them
downloaded. Because of this, they do not use the daily limits two times.
"""

from __future__ import annotations

import hashlib
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import RAILDATA_STORAGE_KEY, RAILDATA_STORAGE_VERSION


class RailDataStorage:
    """A :class:`~.api.raildata.RailDataStore` over ``.storage``."""

    def __init__(self, hass: HomeAssistant, username: str) -> None:
        """Initialize storage for one account."""
        self._store: Store[dict[str, Any]] = Store(
            hass,
            RAILDATA_STORAGE_VERSION,
            f"{RAILDATA_STORAGE_KEY}.{_slug(username)}",
            private=True,
        )

    async def load(self) -> dict[str, Any] | None:
        """Return the last saved data, or ``None`` the first time."""
        return await self._store.async_load()

    async def save(self, data: dict[str, Any]) -> None:
        """Save ``data``, and replace the data saved before."""
        await self._store.async_save(data)


def _slug(username: str) -> str:
    """Return a form of an account name that is safe for a file name.

    Two different names are very unlikely to give the same result.
    """
    folded = username.casefold()
    safe = "".join(character if character.isalnum() else "_" for character in folded)
    digest = hashlib.sha256(folded.encode("utf-8")).hexdigest()[:12]
    return f"{safe}_{digest}"
