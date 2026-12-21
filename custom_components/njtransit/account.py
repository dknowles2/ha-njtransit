"""The RailData account entry.

Before, each RailData commute held its own username and password (PR #81).
So each commute on the same account had its own copy of the credentials and
its own reauth. This module holds the entry that owns them now. There is one
entry for each account. The user types the credentials one time, and reauth
occurs one time. Commute entries on the RailData source store the `entry_id`
of the account entry (`CONF_ACCOUNT`), and they do not store credentials.

This is a separate module because `config_flow` and `__init__` both need it,
and neither must import the other. The flow uses it to make an account while
the user adds a commute. The migration in `__init__` uses it to make an
account for a commute from before the account entry existed.
"""

from __future__ import annotations

from homeassistant.config_entries import SOURCE_IMPORT, ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .const import CONF_ENTRY_TYPE, DOMAIN, ENTRY_TYPE_ACCOUNT


def is_account_entry(entry: ConfigEntry) -> bool:
    """Return whether ``entry`` is a RailData account and not a commute."""
    return entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ACCOUNT


def account_unique_id(username: str) -> str:
    """Return the unique ID of the account entry for ``username``.

    The username is changed to lowercase (case-folded), so ``Someone`` and
    ``someone`` are the same account. RailData usernames are not case
    sensitive. Without this, two entries with the same username in different
    case would not become one entry.
    """
    return f"account:{username.casefold()}"


def account_entries(hass: HomeAssistant) -> list[ConfigEntry]:
    """Return all RailData account entries, in no specific order."""
    return [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if is_account_entry(entry)
    ]


def find_account_entry(hass: HomeAssistant, username: str) -> ConfigEntry | None:
    """Return the account entry for ``username``, if it exists."""
    unique_id = account_unique_id(username)
    for entry in account_entries(hass):
        if entry.unique_id == unique_id:
            return entry
    return None


async def async_create_account_entry(
    hass: HomeAssistant, username: str, password: str
) -> ConfigEntry:
    """Make, add and set up a new RailData account entry.

    This function uses the config flow's `async_step_import`. It does not make
    a `ConfigEntry` directly. The constructor of that class takes some
    arguments that are internal to Home Assistant (`discovery_keys`,
    `subentries_data`, `minor_version`, ...). They are not a stable API for
    integrations, and they changed in past releases. If we made the entry
    here by hand, a future upgrade could break account creation with no error.

    The caller must check the credentials first: a config flow with
    `authenticate(fresh=True)`, or a migration that uses the credentials of a
    commute entry that already works. This function never calls `getToken`
    itself. `async_step_import` only calls `async_create_entry`, and the setup
    of the new entry signs in without `fresh=True`, so it uses the token that
    is already in the account's storage.
    """
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_IMPORT},
        data={CONF_USERNAME: username, CONF_PASSWORD: password},
    )
    entry = result.get("result")
    if isinstance(entry, ConfigEntry):
        return entry

    # `async_step_import` sets the unique ID of the account before it makes
    # the entry. So a second call for a username that already has an account
    # stops with `already_configured`, and does not make a duplicate. A caller
    # that checks first with `find_account_entry` gets the same result. This
    # code is for a caller that did not check first, or for a second Home
    # Assistant process that uses the same storage at the same time.
    existing = find_account_entry(hass, username)
    if existing is not None:
        return existing
    raise HomeAssistantError(
        f"Could not create a RailData account entry for {username}"
    )
