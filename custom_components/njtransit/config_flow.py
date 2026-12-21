"""Config flow for NJ Transit.

One config entry is one *commute*. Its key is the origin/destination pair.
So Short Hills to New York Penn and Short Hills to Hoboken can both exist,
and so can entries in the other direction for the trip home. If the key were
only the origin, the second commute would look like a duplicate.

The first question is which API to use. The website needs nothing, and it is
the default. RailData needs a developer account. It gives the platform from
the signal system before the board shows it. The choice is for each commute,
and it is in the entry's data. So the user changes it in the reconfigure
flow. A change of source replaces the client under all coordinators, so it
needs a reload and cannot be an option.

A RailData commute does not hold its own credentials. It refers to a separate
*account* entry (`account.py`). So for two commutes on one account, the user
types the credentials one time, and the integration checks them and does
reauth one time. For this reason, there is one more choice when the user adds
a commute on RailData: select an account that is already set up, or add a
new one. To add an account, this flow makes a second config entry before it
asks for the stations.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Final

from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .account import (
    account_entries,
    account_unique_id,
    async_create_account_entry,
    find_account_entry,
    is_account_entry,
)
from .api.client import NJTransitClient
from .api.exceptions import (
    NJTransitAuthError,
    NJTransitConnectionError,
    NJTransitError,
    NJTransitQuotaError,
)
from .api.models import Station
from .api.raildata import RailDataClient
from .api.source import RailSource
from .const import (
    CONF_ACCOUNT,
    CONF_DELAY_THRESHOLD,
    CONF_DEPARTURE_COUNT,
    CONF_DEPARTURE_INTERVAL,
    CONF_DESTINATION,
    CONF_DESTINATION_ID,
    CONF_ENTRY_TYPE,
    CONF_FAVORITE_TRAINS,
    CONF_LOOKAHEAD,
    CONF_ORIGIN,
    CONF_ORIGIN_ID,
    CONF_SOURCE,
    CONF_STATUS_INTERVAL,
    CONFIG_ENTRY_VERSION,
    DEFAULT_DELAY_THRESHOLD,
    DEFAULT_DEPARTURE_COUNT,
    DEFAULT_DEPARTURE_INTERVAL,
    DEFAULT_LOOKAHEAD,
    DEFAULT_STATUS_INTERVAL,
    DOMAIN,
    ENTRY_TYPE_ACCOUNT,
    MAX_DEPARTURE_COUNT,
    MIN_INTERVAL,
    SOURCE_RAILDATA,
    SOURCE_WEBSITE,
)
from .coordinator import AccountRuntime, EntryRuntime, NJTransitConfigEntry
from .raildata_store import RailDataStorage

# Home Assistant 2026.10 uses `probatio` for the types of its flows, and
# makes `voluptuous` a name for it at runtime. The versions before 2026.10,
# which `hacs.json` still supports, do not include `probatio`. So only the
# type checker can import it.
if TYPE_CHECKING:
    import probatio as vol
else:
    import voluptuous as vol

SOURCES = (SOURCE_WEBSITE, SOURCE_RAILDATA)

# A special option value that means "not one of the accounts above, but a
# new one".
_ADD_ACCOUNT: Final = "__add_account__"


def canonical_stations(stations: tuple[Station, ...]) -> list[Station]:
    """Change the station list to one entry for each station.

    The API returns 177 rows for 167 stations. Seven identifiers have extra
    titles, so New York Penn is there three times. If the list showed all of
    them, it would look broken.

    The code uses the longest title. If two titles have the same length, it
    uses the first in alphabetical order. The longest name usually gives the
    most information: "Montclair State University Station" and not "MSU
    Station", "Newark Liberty International Airport" and not "EWR Newark
    Airport Station". The alphabetical rule makes sure that the choice does
    not change when the API changes the order of the rows.
    """
    best: dict[str, Station] = {}
    for station in stations:
        current = best.get(station.penta_id)
        if current is None or (-len(station.title), station.title) < (
            -len(current.title),
            current.title,
        ):
            best[station.penta_id] = station
    return sorted(best.values(), key=lambda station: station.title)


def station_options(stations: list[Station]) -> list[SelectOptionDict]:
    """Return the list options, with the station title as the key."""
    return [
        SelectOptionDict(value=station.title, label=station.title)
        for station in stations
    ]


class NJTransitConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for NJ Transit."""

    VERSION = CONFIG_ENTRY_VERSION

    def __init__(self) -> None:
        """Initialize the flow."""
        self._source: str = SOURCE_WEBSITE
        self._credentials: dict[str, str] = {}
        self._account_entry_id: str | None = None
        """The RailData account that this commute will refer to, after the
        user selects it or the flow makes it. ``None`` for the website
        source."""
        self._client: RailSource | None = None
        self._stations: list[Station] = []
        self._suggested_origin: str | None = None

    @property
    def _source_client(self) -> RailSource:
        """Return a client for the selected source. Make it the first time."""
        if self._client is None:
            if self._source == SOURCE_RAILDATA:
                self._client = self._raildata_client()
            else:
                session = async_get_clientsession(self.hass)
                self._client = NJTransitClient(session)
        return self._client

    def _raildata_client(self) -> RailDataClient:
        """Return a RailData client for the account that this flow uses.

        Credentials that the user just typed come first, because the check of
        a new password must use a client made from that password. If there
        are none, this uses the account entry that the user selected or that
        the flow just made. If the account is loaded, it uses the account's
        live client, so that the station list does not use a second sign-in
        to check a password that the account entry already checked. If not,
        it makes a new client from the stored credentials, and that client
        uses the token that is already in the account's storage.
        """
        if self._credentials:
            username = self._credentials[CONF_USERNAME]
            return RailDataClient(
                async_get_clientsession(self.hass),
                username,
                self._credentials[CONF_PASSWORD],
                RailDataStorage(self.hass, username),
            )

        if self._account_entry_id is not None:
            account_entry = self.hass.config_entries.async_get_entry(
                self._account_entry_id
            )
            if account_entry is not None:
                runtime = getattr(account_entry, "runtime_data", None)
                if (
                    account_entry.state is ConfigEntryState.LOADED
                    and isinstance(runtime, AccountRuntime)
                    and isinstance(runtime.client, RailDataClient)
                ):
                    return runtime.client
                username = str(account_entry.data[CONF_USERNAME])
                return RailDataClient(
                    async_get_clientsession(self.hass),
                    username,
                    str(account_entry.data[CONF_PASSWORD]),
                    RailDataStorage(self.hass, username),
                )

        raise RuntimeError("No RailData account selected")

    async def _load_stations(self) -> list[Station]:
        """Get the station list of the selected source, with no duplicates."""
        if self._stations:
            return self._stations

        self._stations = canonical_stations(await self._source_client.stations())
        return self._stations

    # -- choosing a source ---------------------------------------------------

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Select the API to use."""
        return self.async_show_menu(step_id="user", menu_options=list(SOURCES))

    async def async_step_website(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Use njtransit.com, which needs no account."""
        self._source = SOURCE_WEBSITE
        self._credentials = {}
        self._account_entry_id = None
        self._client = None
        self._stations = []
        if self.source == SOURCE_RECONFIGURE:
            return await self._reconfigure()
        return await self.async_step_commute()

    async def async_step_raildata(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Select the RailData account for this commute.

        If there is no account yet, go directly to the credentials form,
        because there is nothing to select.
        """
        accounts = account_entries(self.hass)
        if not accounts:
            return await self.async_step_raildata_account()

        errors: dict[str, str] = {}
        if user_input is not None:
            choice = user_input[CONF_ACCOUNT]
            if choice == _ADD_ACCOUNT:
                return await self.async_step_raildata_account()

            self._source = SOURCE_RAILDATA
            self._account_entry_id = choice
            self._credentials = {}
            self._client = None
            self._stations = []
            if self.source == SOURCE_RECONFIGURE:
                return await self._reconfigure()
            return await self.async_step_commute()

        options = [
            SelectOptionDict(
                value=account.entry_id, label=str(account.data[CONF_USERNAME])
            )
            for account in accounts
        ]
        options.append(SelectOptionDict(value=_ADD_ACCOUNT, label="Add a new account"))
        return self.async_show_form(
            step_id="raildata",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ACCOUNT): SelectSelector(
                        SelectSelectorConfig(
                            options=options, mode=SelectSelectorMode.DROPDOWN
                        )
                    )
                }
            ),
            errors=errors,
        )

    async def async_step_raildata_account(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Get the credentials for a new RailData account.

        If the username already has an account entry, use that entry and do
        not check the password again. The flow does not use a second sign-in
        for an account that this Home Assistant already knows. To correct a
        wrong password for an account that exists, use the reauth of the
        account entry, not this form.
        """
        errors: dict[str, str] = {}
        if user_input is not None:
            self._source = SOURCE_RAILDATA
            self._credentials = {
                CONF_USERNAME: user_input[CONF_USERNAME].strip(),
                CONF_PASSWORD: user_input[CONF_PASSWORD],
            }
            self._client = None
            self._stations = []

            existing = find_account_entry(self.hass, self._credentials[CONF_USERNAME])
            if existing is not None:
                self._account_entry_id = existing.entry_id
                self._credentials = {}
            else:
                errors = await self._check_credentials()
                if not errors:
                    account_entry = await async_create_account_entry(
                        self.hass,
                        self._credentials[CONF_USERNAME],
                        self._credentials[CONF_PASSWORD],
                    )
                    self._account_entry_id = account_entry.entry_id
                    self._credentials = {}

            if not errors:
                if self.source == SOURCE_RECONFIGURE:
                    return await self._reconfigure()
                return await self.async_step_commute()

        return self.async_show_form(
            step_id="raildata_account",
            data_schema=_credentials_schema(user_input),
            errors=errors,
        )

    async def async_step_import(self, import_data: dict[str, Any]) -> ConfigFlowResult:
        """Make a RailData account entry with no user input.

        A user never gets to this step directly.
        `account.async_create_account_entry` runs it. It does this from this
        flow, when the user types a new username, and from
        `async_migrate_entry` in `__init__.py`, when the credentials of an old
        commute must move to an account. It does not make a `ConfigEntry` by
        hand, because then account creation would depend on the constructor
        of that class, which can change between Home Assistant releases.

        This step sets and checks the unique ID, not the caller. So a second
        call for a username that already has an account entry stops, and
        does not make a duplicate. The normal flow's
        `_abort_if_unique_id_configured` does the same.
        """
        username = import_data[CONF_USERNAME]
        await self.async_set_unique_id(account_unique_id(username))
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=f"RailData ({username})",
            data={
                CONF_ENTRY_TYPE: ENTRY_TYPE_ACCOUNT,
                CONF_USERNAME: username,
                CONF_PASSWORD: import_data[CONF_PASSWORD],
            },
        )

    async def _check_credentials(self) -> dict[str, str]:
        """Get a token with the credentials, and return the form errors."""
        client = self._raildata_client()
        try:
            await client.authenticate(fresh=True)
        except NJTransitAuthError:
            return {"base": "invalid_auth"}
        except NJTransitQuotaError:
            return {"base": "quota"}
        except NJTransitConnectionError:
            return {"base": "cannot_connect"}
        except NJTransitError:
            return {"base": "unknown"}
        # Keep the client that just signed in. The station list and the
        # origin check use the same token. They do not each use another of
        # the ten sign-ins each day.
        self._client = client
        return {}

    # -- the commute -----------------------------------------------------------

    async def async_step_commute(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Select an origin and a destination."""
        errors: dict[str, str] = {}

        try:
            stations = await self._load_stations()
        except NJTransitConnectionError:
            return self.async_abort(reason="cannot_connect")
        except NJTransitError:
            return self.async_abort(reason="unknown")

        by_title = {station.title: station for station in stations}

        if user_input is not None:
            origin = by_title[user_input[CONF_ORIGIN]]
            destination = by_title.get(user_input.get(CONF_DESTINATION, ""))

            if destination is not None and destination.penta_id == origin.penta_id:
                errors["base"] = "same_station"
            else:
                unique_id = origin.penta_id
                if destination is not None:
                    unique_id = f"{origin.penta_id}-{destination.penta_id}"
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()

                try:
                    await self._validate_origin(origin.title)
                except NJTransitConnectionError:
                    errors["base"] = "cannot_connect"
                except NJTransitError:
                    errors["base"] = "invalid_station"
                else:
                    return self.async_create_entry(
                        title=self._title(origin, destination),
                        data=self._data(origin, destination),
                    )

        if user_input is not None:
            suggested_origin: str | None = user_input.get(CONF_ORIGIN)
            suggested_destination: str | None = user_input.get(CONF_DESTINATION)
        else:
            if self._suggested_origin is None:
                self._suggested_origin = await self._suggest_origin(stations)
            suggested_origin = self._suggested_origin
            suggested_destination = None

        return self.async_show_form(
            step_id="commute",
            data_schema=self._schema(stations, suggested_origin, suggested_destination),
            errors=errors,
        )

    # -- changing source, and credentials ------------------------------------

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the source of a commute, or the password of a RailData account."""
        if is_account_entry(self._get_reconfigure_entry()):
            return await self.async_step_reconfigure_account()
        return self.async_show_menu(step_id="reconfigure", menu_options=list(SOURCES))

    async def async_step_reconfigure_account(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Update the credentials of a RailData account that exists."""
        return await self._async_update_account_credentials(
            entry=self._get_reconfigure_entry(),
            step_id="reconfigure_account",
            reason="reconfigure_successful",
            user_input=user_input,
        )

    async def _reconfigure(self) -> ConfigFlowResult:
        """Move the entry to the selected source.

        The stations do not change, because both APIs use the same codes.
        But the flow reads the stored titles again from the list of the new
        source, because each API needs its own spelling. For example, the
        website's planner rejects ``Short Hills`` alone, but RailData's list
        gives that name.
        """
        entry = self._get_reconfigure_entry()
        try:
            stations = await self._load_stations()
        except NJTransitConnectionError:
            return self.async_abort(reason="cannot_connect")
        except NJTransitError:
            return self.async_abort(reason="unknown")

        by_code = {station.penta_id: station for station in stations}
        updates: dict[str, Any] = {CONF_SOURCE: self._source}
        if self._source == SOURCE_RAILDATA:
            assert self._account_entry_id is not None
            updates[CONF_ACCOUNT] = self._account_entry_id
        origin = by_code.get(entry.data[CONF_ORIGIN_ID])
        if origin is not None:
            updates[CONF_ORIGIN] = origin.title
        destination = by_code.get(entry.data.get(CONF_DESTINATION_ID, ""))
        if destination is not None:
            updates[CONF_DESTINATION] = destination.title

        # When the entry moves away from RailData, remove the old account
        # reference. The website does not use it. After this entry stops
        # using that account's store, no code must think that the reference
        # is still in use.
        data = {key: value for key, value in entry.data.items() if key != CONF_ACCOUNT}
        return self.async_update_reload_and_abort(
            entry, data={**data, **updates}, reason="reconfigure_successful"
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        """Handle a rejection of an account's stored credentials by RailData.

        The reauth is on the account entry. All commutes that refer to it use
        the same credentials, so one correction fixes all of them. Only the
        account entry starts this flow (SPEC §8.1)."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for new credentials, and check them."""
        return await self._async_update_account_credentials(
            entry=self._get_reauth_entry(),
            step_id="reauth_confirm",
            reason="reauth_successful",
            user_input=user_input,
        )

    async def _async_update_account_credentials(
        self,
        *,
        entry: NJTransitConfigEntry,
        step_id: str,
        reason: str,
        user_input: dict[str, Any] | None,
    ) -> ConfigFlowResult:
        """Check and save new credentials for an account entry that exists.

        The unique ID of the existing account cannot change here. So
        `entry.unique_id`, `entry.title` and the account's storage key always
        agree.
        """
        existing_username = str(entry.data.get(CONF_USERNAME, ""))
        errors: dict[str, str] = {}
        if user_input is not None:
            username = user_input[CONF_USERNAME].strip()
            await self.async_set_unique_id(account_unique_id(username))
            self._abort_if_unique_id_mismatch(reason="wrong_account")

            self._source = SOURCE_RAILDATA
            self._credentials = {
                CONF_USERNAME: existing_username,
                CONF_PASSWORD: user_input[CONF_PASSWORD],
            }
            self._client = None
            errors = await self._check_credentials()
            if not errors:
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]},
                    reason=reason,
                )

        suggested = user_input or {CONF_USERNAME: existing_username}
        return self.async_show_form(
            step_id=step_id,
            data_schema=_credentials_schema(suggested),
            errors=errors,
            description_placeholders={"username": existing_username},
        )

    async def _suggest_origin(self, stations: list[Station]) -> str | None:
        """Return the official title of the station nearest to home.

        Home Assistant already knows where home is, and the endpoint can tell
        which stations are near a location. So the code can find the station
        that the user probably leaves from, and the user does not have to
        look for it in a list of 167. It is only a default; the list does not
        change.

        Returns ``None`` when any data is missing or not known. A suggestion
        is only a help, and a wrong suggestion is worse than none: the field
        would show it already selected, and people do not read fields that
        are already selected.
        """
        latitude = self.hass.config.latitude
        longitude = self.hass.config.longitude
        if not latitude and not longitude:
            return None

        # Always the website. RailData publishes no coordinates, and this is
        # one anonymous request for public data, not a feed (SPEC §2.9).
        # Round to 2 decimal places (about 1.1 km), so that the code does not
        # send the exact home location to a third-party endpoint with no
        # authentication.
        client = NJTransitClient(async_get_clientsession(self.hass))
        try:
            nearby = await client.nearest_stations(
                round(latitude, 2), round(longitude, 2)
            )
        except NJTransitError:
            # Never stop setup because of an extra feature.
            return None

        # The location search gives shorter names than the official list
        # ("Short Hills", not "Short Hills Station"). So match on the
        # identifier that both have, not on the text.
        by_penta = {station.penta_id: station for station in stations}
        for candidate in nearby:
            station = by_penta.get(candidate.penta_id)
            if station is not None:
                return station.title
        return None

    async def _validate_origin(self, title: str) -> None:
        """Make sure that the origin has a departure board.

        :raise NJTransitError: The endpoint did not know the station, or the
            code could not connect to the endpoint.
        """
        await self._source_client.departures(title)

    @staticmethod
    def _schema(
        stations: list[Station],
        suggested_origin: str | None = None,
        suggested_destination: str | None = None,
    ) -> vol.Schema:
        """Return the origin/destination form schema."""
        options = station_options(stations)
        selector = SelectSelector(
            SelectSelectorConfig(options=options, mode=SelectSelectorMode.DROPDOWN)
        )
        # `description` and not `default`. This fills the field, but the field
        # stays required. So the user corrects a wrong guess. The guess is not
        # accepted only because the user pressed submit.
        origin: Any = vol.Required(CONF_ORIGIN)
        if suggested_origin is not None:
            origin = vol.Required(
                CONF_ORIGIN, description={"suggested_value": suggested_origin}
            )
        destination: Any = vol.Optional(CONF_DESTINATION)
        if suggested_destination:
            destination = vol.Optional(
                CONF_DESTINATION,
                description={"suggested_value": suggested_destination},
            )
        return vol.Schema(
            {
                origin: selector,
                destination: selector,
            }
        )

    @staticmethod
    def _title(origin: Station, destination: Station | None) -> str:
        """Return the entry title."""
        if destination is None:
            return origin.title
        return f"{origin.title} to {destination.title}"

    def _data(self, origin: Station, destination: Station | None) -> dict[str, Any]:
        """Return the entry data."""
        data: dict[str, Any] = {
            CONF_ORIGIN: origin.title,
            CONF_ORIGIN_ID: origin.penta_id,
            CONF_SOURCE: self._source,
        }
        if self._source == SOURCE_RAILDATA:
            assert self._account_entry_id is not None
            data[CONF_ACCOUNT] = self._account_entry_id
        if destination is not None:
            data[CONF_DESTINATION] = destination.title
            data[CONF_DESTINATION_ID] = destination.penta_id
        return data

    @staticmethod
    @callback
    def async_get_options_flow(entry: NJTransitConfigEntry) -> NJTransitOptionsFlow:
        """Return the options flow."""
        return NJTransitOptionsFlow()


class NJTransitOptionsFlow(OptionsFlow):
    """Handle the options of a commute.

    The destination is part of the unique ID, so you cannot change it here,
    on purpose. To change it, add another commute.
    """

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the poll intervals and the disruption thresholds."""
        if is_account_entry(self.config_entry):
            return self.async_abort(reason="account_no_options")

        if user_input is not None:
            return self.async_create_entry(data=user_input)

        options = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_DEPARTURE_INTERVAL,
                        default=options.get(
                            CONF_DEPARTURE_INTERVAL, DEFAULT_DEPARTURE_INTERVAL
                        ),
                    ): _seconds(MIN_INTERVAL, 3600),
                    vol.Optional(
                        CONF_STATUS_INTERVAL,
                        default=options.get(
                            CONF_STATUS_INTERVAL, DEFAULT_STATUS_INTERVAL
                        ),
                    ): _seconds(MIN_INTERVAL, 3600),
                    vol.Optional(
                        CONF_DEPARTURE_COUNT,
                        default=options.get(
                            CONF_DEPARTURE_COUNT, DEFAULT_DEPARTURE_COUNT
                        ),
                    ): _count(1, MAX_DEPARTURE_COUNT),
                    vol.Optional(
                        CONF_DELAY_THRESHOLD,
                        default=options.get(
                            CONF_DELAY_THRESHOLD, DEFAULT_DELAY_THRESHOLD
                        ),
                    ): _minutes(1, 60),
                    vol.Optional(
                        CONF_LOOKAHEAD,
                        default=options.get(CONF_LOOKAHEAD, DEFAULT_LOOKAHEAD),
                    ): _minutes(15, 240),
                    vol.Optional(
                        CONF_FAVORITE_TRAINS,
                        default=list(options.get(CONF_FAVORITE_TRAINS, [])),
                    ): self._favorites_selector(
                        list(options.get(CONF_FAVORITE_TRAINS, []))
                    ),
                }
            ),
        )

    def _favorites_selector(self, current: list[str]) -> SelectSelector | TextSelector:
        """Return a list of the trains that go to the destination of this commute.

        The data comes from the route coordinator, so the list shows the
        day's direct trains, not all numbers on the board. Each train shows
        its departure time, because people do not remember which number is
        the 7:33.

        If the entry is not loaded, or the code could not get the schedule,
        this uses free text. An option that you cannot set is worse than an
        option that is not checked.
        """
        entry = self.config_entry
        runtime = getattr(entry, "runtime_data", None)
        route = (
            runtime.route.data
            if entry.state is ConfigEntryState.LOADED
            and isinstance(runtime, EntryRuntime)
            else None
        )
        if route is None or not route.trips:
            return TextSelector(
                TextSelectorConfig(multiple=True, type=TextSelectorType.TEXT)
            )

        seen: dict[str, str] = {}
        for trip in sorted(route.trips, key=lambda t: t.departure):
            clock = trip.departure.strftime("%I:%M %p").lstrip("0")
            seen.setdefault(trip.train_id, f"{trip.train_id} · {clock}")

        # A favorite train saved from a weekday timetable must stay when the
        # user changes the options on a weekend. On a weekend it is in no
        # trip, so without this code it would disappear from the form, with
        # no change by the user.
        for train_id in current:
            seen.setdefault(train_id, train_id)

        return SelectSelector(
            SelectSelectorConfig(
                options=[
                    SelectOptionDict(value=train_id, label=label)
                    for train_id, label in seen.items()
                ],
                multiple=True,
                custom_value=True,
                mode=SelectSelectorMode.DROPDOWN,
                sort=False,
            )
        )


def _credentials_schema(suggested: dict[str, Any] | None) -> vol.Schema:
    """Return the RailData username and password form.

    When the user tries again, the form fills in the username, so a mistake in
    the password does not mean typing both again. It never fills in the
    password.
    """
    username = (suggested or {}).get(CONF_USERNAME, "")
    return vol.Schema(
        {
            vol.Required(
                CONF_USERNAME, description={"suggested_value": username}
            ): TextSelector(TextSelectorConfig(type=TextSelectorType.TEXT)),
            vol.Required(CONF_PASSWORD): TextSelector(
                TextSelectorConfig(type=TextSelectorType.PASSWORD)
            ),
        }
    )


def _seconds(low: int, high: int) -> NumberSelector:
    """Return a selector for a duration in seconds."""
    return NumberSelector(
        NumberSelectorConfig(
            min=low,
            max=high,
            step=10,
            mode=NumberSelectorMode.BOX,
            unit_of_measurement="s",
        )
    )


def _minutes(low: int, high: int) -> NumberSelector:
    """Return a selector for a duration in minutes."""
    return NumberSelector(
        NumberSelectorConfig(
            min=low,
            max=high,
            step=1,
            mode=NumberSelectorMode.BOX,
            unit_of_measurement="min",
        )
    )


def _count(low: int, high: int) -> NumberSelector:
    """Return a selector for a number of items."""
    return NumberSelector(
        NumberSelectorConfig(min=low, max=high, step=1, mode=NumberSelectorMode.BOX)
    )
