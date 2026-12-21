"""The API that a commute reads from, and the client for that API.

This is a separate module from ``__init__``, so that diagnostics and the
config flow can use it without importing all of the setup code.
"""

from __future__ import annotations

from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api.client import NJTransitClient
from .api.raildata import RailDataClient
from .api.source import RailSource
from .const import (
    CONF_ACCOUNT,
    CONF_SOURCE,
    DEFAULT_SOURCE,
    SOURCE_RAILDATA,
)
from .coordinator import NJTransitAccountConfigEntry, NJTransitConfigEntry
from .raildata_store import RailDataStorage


def source_of(entry: NJTransitConfigEntry) -> str:
    """Return the API that an entry reads from.

    Entries made before users could select a source have no ``source``. They
    read from the website, as they always did.
    """
    return str(entry.data.get(CONF_SOURCE, DEFAULT_SOURCE))


def account_entry_for(
    hass: HomeAssistant, entry: NJTransitConfigEntry
) -> NJTransitAccountConfigEntry | None:
    """Return the RailData account entry that a commute refers to, if any."""
    account_id = entry.data.get(CONF_ACCOUNT)
    if not account_id:
        return None
    return hass.config_entries.async_get_entry(account_id)


def store_key(hass: HomeAssistant, entry: NJTransitConfigEntry) -> str:
    """Return the key of the shared store that an entry uses.

    There is one store for each source, and for RailData one for each
    account. The client holds the token, and two entries on different
    accounts must not share a token. A commute does not hold the username, so
    this function reads it from the account entry that the commute refers to.
    """
    source = source_of(entry)
    if source != SOURCE_RAILDATA:
        return source
    account = account_entry_for(hass, entry)
    username = account.data.get(CONF_USERNAME, "") if account is not None else ""
    return f"{source}:{username}"


def build_client(hass: HomeAssistant, entry: NJTransitAccountConfigEntry) -> RailSource:
    """Return a client that uses the credentials of a RailData account entry.

    Call this only for an entry that holds a username and password: an
    account entry. Never call it for a commute. Commutes do not hold
    credentials since the RailData account entry exists.
    """
    session = async_get_clientsession(hass)
    username = str(entry.data[CONF_USERNAME])
    return RailDataClient(
        session,
        username,
        str(entry.data[CONF_PASSWORD]),
        RailDataStorage(hass, username),
    )


def website_client(hass: HomeAssistant) -> RailSource:
    """Return a client for the website source, which needs no credentials."""
    return NJTransitClient(async_get_clientsession(hass))
