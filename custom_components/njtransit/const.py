"""Constants for the NJ Transit integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "njtransit"

# Config entry schema version. We increased it when the RailData account
# became a separate entry. Before, a commute entry held its own username and
# password. Now it refers to an account entry. See `async_migrate_entry` in
# `__init__.py`.
CONFIG_ENTRY_VERSION: Final = 2

CONF_ORIGIN: Final = "origin"
CONF_ORIGIN_ID: Final = "origin_id"
CONF_DESTINATION: Final = "destination"
CONF_DESTINATION_ID: Final = "destination_id"

# The type of config entry. All entries from before this field existed are
# commutes. So commute entries do not set it; only account entries set it.
CONF_ENTRY_TYPE: Final = "entry_type"
ENTRY_TYPE_ACCOUNT: Final = "account"
"""A RailData account: the username, the password, and the shared client,
token and schedule store. All commutes that refer to the account poll through
it. An account entry has no entities."""

# A commute entry on the RailData source stores the ID of its account entry
# here. It does not store its own credentials.
CONF_ACCOUNT: Final = "account"

# The API that gives the data. It is in the entry's data and not in its
# options, because a change replaces the client of all coordinators. That
# needs a reload; it cannot change while the entry runs.
CONF_SOURCE: Final = "source"
SOURCE_WEBSITE: Final = "website"
"""The private GraphQL endpoint that njtransit.com uses. It needs no
account."""
SOURCE_RAILDATA: Final = "raildata"
"""NJ Transit's documented RailData API. It needs a developer account. It
gives the track from the signal system before the board shows it."""
DEFAULT_SOURCE: Final = SOURCE_WEBSITE

CONF_DEPARTURE_INTERVAL: Final = "departure_interval"
CONF_STATUS_INTERVAL: Final = "status_interval"
CONF_DEPARTURE_COUNT: Final = "departure_count"
CONF_DELAY_THRESHOLD: Final = "delay_threshold"
CONF_LOOKAHEAD: Final = "lookahead"
CONF_FAVORITE_TRAINS: Final = "favorite_trains"

DEFAULT_DEPARTURE_INTERVAL: Final = 60
DEFAULT_STATUS_INTERVAL: Final = 120
DEFAULT_DEPARTURE_COUNT: Final = 3
DEFAULT_DELAY_THRESHOLD: Final = 10
DEFAULT_LOOKAHEAD: Final = 90

MAX_DEPARTURE_COUNT: Final = 10

# Each response has a `maxAge: 30` cache value, so NJ Transit's own CDN
# keeps each response for 30 s. A shorter poll interval gets no new data and
# puts unnecessary load on their servers.
MIN_INTERVAL: Final = 30

STATIC_INTERVAL: Final = timedelta(hours=24)
ROUTE_INTERVAL: Final = timedelta(hours=24)

# Storage key for the data that the RailData client must not get two times:
# its token (ten a day) and the schedule of each station (five a day). There
# is one file for each account.
RAILDATA_STORAGE_KEY: Final = f"{DOMAIN}.raildata"
RAILDATA_STORAGE_VERSION: Final = 1
