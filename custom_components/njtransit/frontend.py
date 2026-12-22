"""Serve the Lovelace card that is part of this integration.

Most custom cards are in a separate HACS repository. This card is not,
because HACS installs one category for each repository. A card in its own
repository is a second thing to install and to update, and its version can
be different from the entity attributes that it reads, with no warning. When
the integration serves the card, the card and the sensors always have the
same version.

The cost: we must commit the built bundle, because HACS copies files and runs
no build. `frontend/` holds the source. CI builds the card again and checks
that the committed copy is the same.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN

# The URL that the browser requests for the bundle, and the file name on disk.
URL: Final = f"/{DOMAIN}/njtransit-card.js"
BUNDLE: Final = "njtransit-card.js"

# This flag is set after the card is registered, so that a second commute does
# not register it again. If you register the same static path two times, it
# raises an error. If you add the same URL two times, the browser loads the
# module two times. The second load runs `customElements.define` again, which
# raises an error for a name that is already defined, and the rest of the
# module does not register.
_REGISTERED: Final = f"{DOMAIN}_card_registered"


@callback
def bundle_path() -> Path:
    """Return the path on disk of the built card."""
    return Path(__file__).parent / "frontend" / BUNDLE


async def async_register_card(hass: HomeAssistant) -> None:
    """Serve the card and tell the frontend to load it.

    If the bundle is missing, this is not an error. If you run from a source
    checkout with no build, the integration works and the card does not. That
    is better than no sensors.
    """
    # Set the flag here, before any `await`. This position is what makes the
    # code correct. Home Assistant sets up the entries of one domain at the
    # same time. If there is one `await` between the check and the set, both
    # commutes see no flag and both continue. Then the second call to
    # `async_register_static_paths` raises `Added route will never be
    # executed`, and the second commute fails to set up because of the card.
    # Release 2026.8.11 had this bug: for all users with two commutes, the
    # evening commute did not set up.
    #
    # `dict.get` and `dict.__setitem__` do not yield, so nothing can run
    # between them. The shared store uses `_SETUP_LOCK` for the same race, and
    # a lock would also work here. But the check and the set have no `await`
    # between them, so a lock would protect nothing.
    if hass.data.get(_REGISTERED):
        return
    hass.data[_REGISTERED] = True

    # This check is after the flag, on purpose. If the bundle is missing, the
    # flag stays set, so the next entries stop here. They do not check again
    # for a file that cannot appear while Home Assistant runs.
    path = bundle_path()
    if not await hass.async_add_executor_job(path.is_file):
        return

    await hass.http.async_register_static_paths(
        # No cache headers. The URL has no content hash, so a cached copy
        # would stay after an integration update. The old card would then
        # show attributes that the sensors no longer send.
        [StaticPathConfig(URL, str(path), False)]
    )
    add_extra_js_url(hass, URL)
