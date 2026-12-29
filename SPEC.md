# NJ Transit Home Assistant Integration — Design Spec

Status: v1 implemented
Scope of this document: v1 (departures + alerts)

All of the v1 scope below is built and tested. Where the work showed that
this document was wrong, the section tells you so. We did not change those
sections without a note. See §2.6 (the number of trips for each planner call),
§3.5 (station aliases) and §6.4 (the line names on the board). Each of these
corrects a wrong assumption that this document made.

## 1. Goals

Give correct, structured rail data for one commute. This replaces `rest:` and
`template:` YAML that users write by hand.

The problem that v1 solves: **each NJ Transit feed has problems that the other
feed does not show.** Seen on 2026-08-03 at 08:04 ET:

- `getSystemStatus` gave 5 live M&E alerts. They named trains 6612, 6607,
  6324, 6311 and 6610.
- At the same time, the Short Hills departure board showed train **6320 to New
  York** as `Cancelled`. The alert feed did not mention it.
- Train 6311 was in both feeds: `CANCELLED` on the board, and "cancelled" in
  lowercase in the alert text.

To know reliably if a commute has a problem, the integration must combine both
feeds and match them by train number. This matching is the main value of the
integration.

### v1 scope

- Next-train sensors, filtered by destination, with full timestamps
- Live delay in minutes
- Crowding for each car (see §2.3; the board response already has it, so it
  needs no extra request)
- Line alert and advisory sensors, with the train numbers taken from the text
- A disruption binary sensor that combines the feeds
- A calendar of scheduled departures (§2.6)
- A config flow and an options flow

### Not in v1

- Full trip details from `getTripPlannerSchedule`: fares, `redNotes` /
  `footnotes`, walking connections, PATH alternatives. v1 uses this query, but
  keeps only the train IDs and the times (§2.5, §2.6). It does not show the
  other trip data.
- Finding the nearest station with `getTrainScheduleStationsRailForDVClose`
  and a `device_tracker`
- Bus and Light Rail (`getBusDV5`, `getLightRailSchedule`, `getBusStops`)

## 2. API reference

Endpoint: `POST https://www.njtransit.com/api/graphql/graphql`
No authentication. Not documented and not official.

We took the operation definitions below from the site's own Nuxt bundles
(`/_nuxt/*.js`). We did not guess them. They are the exact queries that
njtransit.com sends. On 2026-08-04, 41 bundles from `/`, `/dv-to` and
`/schedules-and-fares` gave 22 named operations: `Actions`, `BreakingNews`,
`BusDirections`, `BusStops`, `DVCloseStation`, `GetTripStops`, `Index`,
`LightRailDV`, `LightRailSchedule`, `Page`, `PDFSchedules`, `SystemStatus`,
`SystemStatusGlobal`, `TrainDepartureScreens`,
`TrainScheduleStationsLightRailForDV5`,
`TrainScheduleStationsLightRailForSchedulesLine`, `TrainStopList`,
`TripPlannerAlternates`, `TripPlannerGoogleAddress`,
`TripPlannerReverseGoogleAddress`, `TripPlannerSchedule`,
`WalkingDirections`.

If you think that NJ Transit changed the API, run the extraction again on new
bundles. Introspection is off, and this is the easiest way to get the same
information. `scripts/extract_ops.py --diff` exits with a non-zero code if the
operations changed.

The extractor also reports root fields that the bundles use but that are in no
operation that it can read. These are queries stored in short, renamed
constants that have no `query Name` header, so the regular expression cannot
find them. At this time it finds `getBusAlertsAdvisories`, `getBusRoutes`,
`getNavMenus`, `getNewSchedules`, `getRecentDVStations`,
`getTrainScheduleStationsRailForSchedules`, `getTransitionRawChildren`,
`getTripPlannerLocations` and `getTripPlannerLocationsHome`. All of them are
for features that are not in v1 (bus, light rail, PDF timetables, site
navigation), and v1 needs none of them. You can call them with queries that
you write by hand.

`PAGES` in the extractor sets which pages it reads. It cannot see an operation
that only a page outside that list uses. Before you decide that something does
not exist, add more pages to `PAGES`.

### 2.1 Operations used by v1

**`SystemStatus`**. This version has two fields that the YAML setup does not
have:

```graphql
query SystemStatus {
  getSystemStatus { abbreviation message msg_richtext msg_url service advisoryAlert }
}
```

`msg_richtext` contains HTML. `msg_url` is a link to a full advisory page. Both
were empty on all live alerts (`advisoryAlert: "0"`) in our samples. We expect
them to have values for planned advisories. Treat both as optional.

**`TrainDepartureScreens`**. This is the site's full selection. It has many
more fields than the version that the YAML setup uses:

```graphql
query TrainDepartureScreens($station: String!) {
  getTrainDepartureScreens(station: $station) {
    items {
      background color departureDate destination inlineMessage line lineAbbreviation
      status track trainID
      stops { departed dropOff name status time }
      capacity { sections { position cars { color number } } }
    }
    bannerMsg twitterAccounts { title twitter } fullScreenMsg
  }
}
```

**`TrainScheduleStationsRailForDV`**. This is the official list of station
names:

```graphql
query { getTrainScheduleStationsRailForDV { title pentaStationID accessible } }
```

It returns rows such as
`{"title": "Short Hills Station", "pentaStationID": "RT", "accessible": false}`
and
`{"title": "New York Penn Station", "pentaStationID": "NY", "accessible": true}`.

It has 177 rows, but only **167 different stations**. The list has extra
names for some stations, so `title` is not a unique key. The config flow uses
this list, not `getTrainStations`. See §3.5 for how to remove duplicates and
for the problems with names.

### 2.2 `stops` is always empty on the board

The site's own query asks for `items[].stops`, but it was `[]` for all 19
rows. When the user opens a row, the site loads the stops with a separate
`TrainStopList($train)` call:

```graphql
query TrainStopList($train: String!) {
  getTrainStopList(train: $train) { departed dropOff name status time }
}
```

That call does return data (18 stops for train 6607). **Result:** the stops of
a train cost one request for each train, and you cannot get them from the
board request. So stop tracking was built for one train only: the favorite
train (`ProgressSensor`, §5.3). To do it for each departure would multiply the
number of requests by the number of rows on the board.

Look at the selection: `departed dropOff name status time`. **Stops have no
track field.** Only the board gives the track, and it gives the track only for
departures from the station in the query. See §3.8.

### 2.3 `capacity` is real and needs no extra request

The board response already has the crowding for each car, so it costs no extra
request:

```json
{"sections": [{"position": "Front", "cars": [{"color": "#0B6623", "number": "5558"}]},
              {"position": "Middle", "cars": [...]}, {"position": "Back", "cars": [...]}]}
```

Colors seen: `#0B6623` (green) and `#FFD300` (yellow). We think that there is a
red value, but we did not see one. **The list of colors is not complete, and
the code must not treat it as complete.** Map the known colors to a
`CrowdLevel` enum, and use `UNKNOWN` for all other colors.

Only 5 of 19 rows had it. It has values for departures that leave soon, when
the cars of the train are known. If `capacity` is not there, that is normal.
It is not an error.

`position` is `Front`, `Middle` or `Back`. A rider can use this directly, for
example: "get on one of the last three cars."

### 2.4 `getTripPlannerSchedule.realtime` has no data. Do not use it

For each leg, the trip planner declares:

```graphql
realtime {
  estimatedminutes estimatedtime trend adherence stopadherence tripcanceled
  lat long vehicle reliable polltime querytime speed stopped
}
```

In the schema, `adherence` and `tripcanceled` are structured versions of the
data that §6.2 and §6.3 calculate with guesses from text. **We tested this on
2026-08-03 at about 09:20 ET, during an M&E disruption. `realtime` was `null`
on all legs.** This was true for all three Short Hills → NY Penn trips
(`routeType: "C"`). It was also true for all legs of two bus trips
(`routeType: "B"`, Newark → Jersey City and Newark → Irvington) that left soon
after the query.

It was null for rail *and* bus, for trips on the same day that left soon. So
this endpoint does not fill this block at all. **Decision: v1 continues to get
live data from the board, and keeps the methods in §6.2 and §6.3.** Do not do
more work on this without new evidence.

### 2.5 The trip planner is still useful as a timetable

The test gave a better result than the one that it looked for. The `block`
values of trip planner legs are the same identifiers as the board's `trainID`
values. A query for Short Hills → New York Penn Station returned blocks `411`,
`6628`, `6328` and `480`. At the same time, the Short Hills board showed train
IDs that included `411`, `480` and `6328`. (`6628` leaves after the last of
the board's 19 rows.)

This gives a **much better destination filter than a text match on the
board's `destination` label**:

1. One time each day, use `getTripPlannerSchedule` to find the trains that go
   from the origin to the destination. This is timetable data only, with no
   live part, so one update each day is enough.
2. Show only the board rows whose train ID is in that set.

Why it is better:

- **It finds trips where you change trains.** Trip 0 was Gladstone train `411`
  to Summit, then `6628` to Penn. The board label of `411` is `Summit`, so a
  text filter for "New York" would have removed a good way to get to work.
- **It removes trains that only look correct**: trains whose label mentions New
  York but that you cannot use for the trip.
- **It continues to work when NJ Transit changes the words of a label**
  (`"New York"` or `"New York -SEC"`).

Cost: one more query each day, and a third set of station names (§3.5).

Call parameters. In practice, all are necessary. If you do not send `date` and
`time`, the query fails with a general "unable to find trips" error:

```
origin/destination : "Short Hills Station", "New York Penn Station"   (see §3.5)
timeOption         : "D"
date               : "08/03/2026"     MM/DD/YYYY  — "2026-08-03" returns HTTP 500
time               : "9:30 AM"        H:MM AM/PM
travelMode         : "CT"             rail + PATH — NOT the site default (below)
maxWalkingDistance : "1.00"
minimizeTime       : "T"
accessible         : the site sends the *strings* "true"/"false" despite the Boolean type
```

`routeType` values: `C` commuter rail, `B` bus, `T` PATH, `L` light rail, `X`
NYC subway, `W` walking connection. Legs that are not rail have blocks from
different ID systems (PATH `114992`, bus `126GV026`). Use `routeType` to keep
them out of the train-ID matching.

**`travelMode` is the only parameter that this integration does not copy from
the site.** njtransit.com sends `BCTLXR`, which is all modes. This integration
sends `C`, commuter rail only. §2.7 keeps only direct trains, so it removes
all trips that the other modes give. A full-day query, Short Hills → New York
Penn, on the same service day:

| `travelMode` | calls | what the extra modes add |
|---|---|---|
| `BCTLXR` (site) | 24 | bus and subway itineraries, all discarded |
| `CT` | 21 | PATH itineraries, all discarded |
| `C` (ours) | 18 | nothing to discard |

The planner gives exactly three trips for each call (§2.6). So each trip that
the code will remove takes the place of a direct train. Thus a smaller set of
modes needs fewer calls *and* finds more trains. This is not usual, so we note
it here.

The other modes also make the trips that they return worse. With `BCTLXR`, the
planner gave train `880` as Hoboken, then the `126` bus, then the subway
(1 hr 17 min). On **no page** did it show the rail trip with a change at
Newark Broad Street, which gets to Penn 24 minutes earlier.

### 2.6 Paging the planner: necessary for correct data, and it gives the calendar

**The planner gives exactly 3 trips for each call.** The date, the time and
the day of the week do not change this. (We checked weekday mornings, a future
Tuesday and a Saturday.) The 3 trips often use the same first train with
different connections, so one call gives about 2 different trains.

This makes the §2.5 filter wrong, not only the calendar. One query at 9:30 AM
for Short Hills → NY Penn gives 4 trains. **The real service day has 51.** A
destination filter made from one call would hide almost all of the trains
that you can use. `RouteCoordinator` must request page after page.

The paging method: move `time` past the latest departure seen, and do this
again until the whole day is done:

```
cur = 4:00 AM
while cur < 11:59 PM:
    trips = planner(date, cur)
    firsts = [first C-leg onStopTime for each trip]
    if not firsts: break
    record each (block, onStopTime, last C-leg offStopTime)
    cur = max(firsts) + 1 minute        # guard: if this does not advance, += 30 min
```

Measured for Short Hills → New York Penn on a normal weekday: **18 calls, 41
different trains** with the `C` travel mode that this integration sends
(§2.5). Of these, 23 are direct and pass the §2.7 filter. The first
measurement, 24 calls and 51 trains, used the site's `BCTLXR`. At one time each
day for each commute, both numbers are very small compared with the board's
1440 polls each day.

The code needs **17 calls** for the same day, because it moves to the latest
departure on each page and does not move in fixed steps.
`tests/fixtures/planner_day_short_hills_to_ny.json` holds the schedule that we
saw. A fake pager uses it and gives three trips for each call, so the call
count is a test assertion, not only a note.

The guard is important. Without it, the loop never stops if all three trips
on a page leave at the same time. Always set a maximum number of loops too.

Paging already gives `(train, departure time, arrival time)` for the whole
service day. So the calendar (§9) needs almost no more work: it is the same
data, shown in a different way.

### 2.7 Direct trains only

The destination filter keeps only **direct trains**, where you stay on one
train for the whole trip. A trip with a change of train is a real way to
travel. For example, train `880` shows `Hoboken` on the board, but it gets to
Penn Station at 7:03 PM with a change at Newark Broad Street, before the
direct train that leaves 21 minutes later. But the board cannot tell you
where you change, or that you must change. A row that shows a different
destination from yours is worse than no row.

For Short Hills → New York Penn: **23 direct trains a day, and 18 more that
need a change** (the 400-series Gladstone Branch trains, and the
Hoboken trains `480`, `481`, `626`, `682`, `880`, `882`).

**A direct train is not `len(train_ids) == 1`.** `train_ids` counts only rail
legs. A train to Hoboken that continues on PATH has one train ID, but it is not
a direct trip. `ScheduledTrip.transport_legs` counts all legs that you ride, in
all modes. `has_transfer` is `transport_legs > 1`. It does not count walking
connections, or the extra marker leg that the planner adds. The code finds the
marker leg by a null `offStopDescription`, not by a null block, because we saw
a real subway leg with a block of `""`.

**If no direct train runs, the filter keeps the trips with a change.** For a
pair of stations with no direct train at any time of day, an empty board would
look like "no trains" and not "no direct trains". So the code keeps the trips
with a change, and writes this to the log. This usually happens for trips
between two branches. In one check, Gladstone → New York Penn had only one
direct trip. So this case is close to happening on such routes, also when it
does not happen.

The match on the destination label (§9) does not change. It keeps rows whose
label names the destination, and those trains are always direct. Train `6320`
is cancelled, has the label `New York`, and is not in the planner data. It
still shows on the board.

**The arrival time of a trip is the end of the whole trip, not the end of the
last rail leg.** These are different when the trip continues by a different
mode, and the time of the rail leg is always too early. Train `480` gets to
Hoboken at 10:12 AM and to Penn Station at 10:37 AM by PATH. NJ Transit's own
`duration` says `1 hr 7 min`. The time of the rail leg gave a 42-minute trip.
This bug was released: the calendar event showed the wrong end time and the
correct duration text together.

### 2.8 Rail line codes (`getTrainLines`)

```
BNTNM  Montclair Line           MNBN   Main-Bergen County Line
NJCLL  NJ Coast Line (Bay Head) PASC   Pascack Valley Line
MNBNP  Port Jervis Line         ATLC   Atlantic City Rail Line
MNEG   Gladstone Branch         BNTN   Montclair-Boonton Line
PRIN   Princeton Shuttle        RARV   Raritan Valley Line
NJCL   North Jersey Coast Line  MNE    Morris & Essex Line
NEC    Northeast Corridor
```

`getSystemStatus.abbreviation` does **not** always use these codes. See §6.4.

### 2.9 The RailData source

All of the sections above are about the website. The integration can also read
from NJ Transit's **RailData API**:
`POST https://raildata.njtransit.com/api/TrainData/<method>`, with form-encoded
data. The "RailData API v2.1" PDF documents it. You get the PDF with a
developer account from `developer.njtransit.com`. DepartureVision uses this
documented API. That is why §12 was correct when it said that this API "would
be a sturdier foundation". It is also why its board rows use the same words
as the website: the same `LINE` titles (`Northeast Corrdr`, `No Jersey
Coast`), the same abbreviations such as `M&E`, and the same status phrases
(`in 9 Min`, `BOARDING`, `All Aboard`). The format is different: keys are in
upper case, all values are strings, and times are full timestamps
(`14-Sep-2026 09:32:00 PM`) and not clock times only. It also gives one thing
that the website cannot give at all.

**The user selects the API for a commute at setup, and the entry's data stores
it** (`source`: `website` or `raildata`). Entries made before this choice
existed have no `source`, and they read the website. Both clients have the
same six methods, declared as the `RailSource` protocol in `api/source.py`.
No code above `api/` can tell the two clients apart. To change the source, use
the reconfigure flow, not an option, because the change replaces the client
under all coordinators. The shared coordinator store has a key for each
source, and for RailData also for each account. A board that the integration
polls from each source is a different feed, and the RailData client holds a
token that belongs to one account.

**A commute on the RailData source does not hold its own credentials.** It
stores `account`: the `entry_id` of a separate account entry (`account.py`,
with `entry_type: "account"` in its data). The account entry holds the
username and password, signs in one time, and owns the shared
`RailDataClient` and the `CoordinatorStore` made from it. All commutes on the
same account refer to the same account entry. So two commutes with the same
password do not each check it and sign in again. When a user adds a second
commute on an account that is already set up, setup shows the account in a
list and does not ask for credentials again. The account entry has no
entities.

The setup of a commute needs its account entry to be loaded. If it is not
loaded, setup raises `ConfigEntryNotReady`. Home Assistant then tries again
with its own retry delay, and setup works when the account is loaded. When the
account entry unloads (for a reauth reload, or when the user removes it), it
reloads all commutes that refer to it. If the account is not there when they
start again, they get the same `ConfigEntryNotReady` retry. They do not
continue to poll a client that no longer exists. §8.1 describes the flow.
`__init__.py` divides setup and unload between `_async_setup_account_entry`
and `_async_setup_commute_entry` in the same way.

Before this change, each commute entry had its own copy of the username and
password. `async_migrate_entry` moves the credentials of an old entry to an
account entry. It finds the account entry by username, or makes a new one. So
two old commutes with the same username go to one account entry, not two.

**Method mapping.** For each question that the integration asks:

| Question | Website | RailData | Notes |
|---|---|---|---|
| departure board | `getTrainDepartureScreens` | `getTrainSchedule19Rec` | same 19-row limit; `STATIONMSGS` goes into `banner_message` / `fullscreen_message` |
| stop list | `getTrainStopList` | `getTrainStopList` | `DEP_TIME` is the timetable, `TIME` the estimate; the model wants the timetable (§6.2) |
| station list | `getTrainScheduleStationsRailForDV` | `getStationList` | no alias rows; **`STATION_2CHAR` is the same code as `pentaStationID`** (RT, NY, HB), so an entry can change source and keep its identity |
| lines | `getTrainLines` | Appendix VI, as a table | uses the *website's* alert codes (`MNE`, `NEC`), so `alert_line_codes` needs no second set of codes |
| alerts | `getSystemStatus` | `getStationMSG` with empty station and line | one `SystemAlert` for each line in `MSG_LINE_SCOPE`, as the website repeats an alert for more than one line; `is_advisory` is always `False` — the feed has only live messages, so the advisories sensor shows 0 for this source |
| day's trains | `getTripPlannerSchedule`, paged | `getStationSchedule` for origin and destination, joined on train number | direct trains only, which is the §2.7 filter anyway; where no direct train runs, the route uses label matching and does not show trips with a change |
| coordinates | `TripPlannerAlternates` / `DVCloseStation` | — | **always the website**, for both sources. RailData publishes none; this is one anonymous request for public data, not a feed |
| signaled track | — | `getVehicleData` | see below |

**Three documented limits control the design of the client.** You can call
`getToken` ten times a day, and its token is valid for 24 hours. You can call
`getStationSchedule` five times a day. You can call the live-data methods
40,000 times a day. So the client gives the token and each station-day that it
downloads to a store. The integration keeps that store in
`.storage/njtransit.raildata.<account>`, so a restart uses no calls.

If the API says `Invalid token.`, the client removes the token and gets a new
one, one time only for each call. Two entries on one account share a client,
so they share the token and every schedule that either downloaded. The
commute in the other direction needs no more schedule calls.

`Authenticated: False` raises `NJTransitAuthError`. During the setup of the
account entry, this becomes `ConfigEntryAuthFailed` directly. During a poll of
a shared coordinator, it goes through the `auth_failed` callback of
`CoordinatorStore.adopt` to the account entry (§8.1). So Home Assistant asks
for new credentials on the account entry, and does not try again and use more
of the ten sign-ins each day. `Daily usage limit` raises
`NJTransitQuotaError`, and you can try again after midnight Eastern time.
Credentials are in the data of the *account* entry (§8.1), never in a
commute's data. The integration never logs them, and diagnostics never shows
the data of either entry.

**NJ Transit publishes the schedule for a day at midnight of that day, and
gives nothing about tomorrow before then.** So `scheduled_trips(on=tomorrow)`
returns an empty result and makes no call. The route coordinator (for both
sources) now updates at 01:45 local time each day, not one day after setup. So
a commute that you set up at 15:00 does not show yesterday's trains until
15:00 tomorrow. The 27-hour period can also contain two runs of the same train
number, one day apart. That is why the join limits a trip to six hours.
Without that limit, the 00:05 departure of train 3201 was joined with the next
day's run, and gave a 1440-minute trip.

**Station names are a sixth set of names.** RailData uses `Short Hills` where
the website uses `Short Hills Station`, and its list has no alias rows. An
entry stores the title and the code, and both sources use the same code. So
setup calls `RailDataClient.remember(title, code)`, and the client never
needs the list to find a title that the entry was set up with. For other
titles, the client uses the list: first an exact match, then a match by words.
A reconfigure reads the titles again by code from the list of the new source,
because the website's planner rejects `Short Hills` alone (§3.5). Without
this, the route filter would stop working correctly after a change of source.

**Track translations.** Appendix II of the documentation lists six stations
where the feed gives the railroad's track number but the signs show something
different. For example, track `4` at Secaucus Lower Level is platform `E`. The
client changes these values when it parses the data, by station code. So
`Departure.track` means the same thing for both sources.

**The signaled track. This is the main reason for this source.**
`getVehicleData` gives the last track circuit of each running train. A track
circuit is a section of track that the signal system monitors, with a name
such as `JO-AJO13ATK`. At New York Penn, these names decode to platforms:

```
platform = 22 - n      n after "AJO" in JO-AJO13ATK or JO-AJO16TK, or the two digits after "-A" in AA-A190TK
```

The letter after the number is `A`, `B`, or there is no letter. The form with
no letter occurs one time in eight. We did not see it for the first week, and
for that reason the one train that we checked it against got thirteen minutes
less warning.

Only circuits that end in `TK` are track circuits. `R`, `P`, `N`, `UP` and
`DP` are route and switch indications, where a train waits at a signal. They
decode to nothing, with one exception: `AA-145R`, which is where the feed
shows a train standing at **platform 1**. The feed never shows a train on
`AA-A210TK`, which is the circuit that the formula gives for platform 1. So
until 2026-12, the decoder missed four fifths of the trains at track 1, but
only about one fifth at tracks 2 to 4. Over 72 weekdays (2026-09-10 to
2026-12-18), 1,079 of the 1,094 departures that were on `AA-145R` when the
board first showed a track left from track 1. The feed never showed an
eastbound train on it. When we decoded it, the decoder found a platform for
78% of posted departures, not 69%, with the same 99.5% accuracy. For the
departures that it added, the median warning was 17.5 minutes before the
board. The routes that a train uses when it leaves platform 1 (`AA-143R`,
`AA-139R`, ...) still decode to nothing, because the train has already left.

We wrote this as a guess from five pairs on the first night. The next ten
pairs confirmed it, and it was correct for **229 of 231** board postings over
the next days. The board shows the track at a median of 10 minutes before
departure. The signal shows the train at its platform at a median of 18
minutes before departure in the morning rush, 21 in the evening, and about 30
in the middle of the day. This is true for the 65% of departures whose train
is at a platform under its own train number. The signal does not help for the
other third. The feed removes an arriving train when its trip is complete,
and that is usually before the train gets to the platform, in the tracks
outside the station. A faster poll does not change this. We measured at
10-second and 30-second intervals on two weekdays, one after the other: 7% and
10% of morning-rush arrivals were seen at a platform. This is the limit of the
feed. A map from the tracks outside the station to the platforms could help,
but that is future work.

**You cannot predict the arrival platform from the train number.** We checked
this in #130 over the same 72 weekdays, with a leave-one-day-out test, against
a 60% target that we set before the test. The most common platform for each
inbound train number was correct 27% of the time. That is the same as always
guessing platform 8. Also on the data used to make it, a train arrived at its
most common platform only 35% of the time. The most consistent trains got 56%,
but they were only 5% of arrivals. When we used this for the inbound train of
each departure, it was correct for 5% of the departures that the signal
misses. The arrivals that the feed can see are mostly on 8 and 11, and the
departures that it misses were mostly on track 1. Do not do this test again.

`getVehicleData` shows only trains that moved in the last five minutes. So a
train that waits at its platform disappears from the feed, and comes back when
it starts boarding. For this reason, the client *remembers* the last platform
where it saw each train, by station, train number and scheduled departure. It
continues to report that platform while the train is not in the feed.

- If the client sees the train at a different platform, it uses the new
  platform.
- If the client sees the train at a place that is not a platform (the tracks
  outside the station, or a switch), it clears the value, because the train
  has moved away.
- If the client cannot read the feed, it changes nothing.

The client forgets a train when it leaves the board. So the memory holds no
more than the board's nineteen rows, and a later trip with the same number
starts with no value.

§3.8 says that the website cannot give "which track has a train on it". That
is true: the website cannot. This source can. The client puts the value in
`Departure.signaled_track`. It matches by train number and by scheduled
departure from the origin, so a train that is still under yesterday's number is
not used for this train. **It does not put the value into `Departure.track`,
on purpose.** The board is the official answer.
`scripts/signal_accuracy.py` measures the signal against the board. If the code
recorded a signaled platform as a board posting, the script would compare the
signal with itself. Code that wants one answer reads `Departure.track_source`
(`board` / `signaled` / `None`). `api/circuits.py` has one decoder for each
station. Only `NY` exists. All other stations give `None`, not a guess.

**What `getStationMSG` returns, confirmed on 2026-09-14 at 22:10.** If both
parameters are empty, it returns the whole feed. With a station, it returns
the messages for the lines that serve that station (an M&E alert came back for
`NY` and not for `NP`). With a line code, it returns the messages for that
line. So one call with both parameters empty gives the system status, and the
client makes that one call. Live messages have `MSG_RICHTEXT` and `MSG_URL` as
well as the documented fields. These go into `SystemAlert.message_html` and
`.url`.

## 3. Limits found by testing

We saw each of these directly. The client must obey all of them.

### 3.1 One null field makes the whole response null

`getTrainStations { latitude }` returns `data: null` for the whole query,
because `Station.latitude` cannot be null in the schema but is null in the
data:

```
Cannot return null for non-nullable field Station.latitude
```

The same `Station` type returns `latitude` correctly through `getStations`.
**Result:** each query has a fixed field selection. Never add fields only
because they could be useful. Do not make a general "get a Station" helper.
Use the site's own selections (§2), because we know that they work.

### 3.2 A WAF rejects arguments in the query text

```graphql
{ getSystemStatus(service: "Rail") { abbreviation } }   →  {"status":400,"message":"Malformed request"}
```

The same call works as a named operation with `variables`. **Result:** always
send named operations with a `variables` object. Never put arguments into the
query string. Note that the WAF response is *not* a GraphQL response, so it
needs a separate error path.

### 3.3 Introspection is off

Apollo rejects `__schema` and `__type`. We know the schema from the site
bundles (§2) and from the error messages of test queries. **Result:** we do not
generate code from the schema. We write and maintain the types by hand. The
fixed fixtures make a change in the API a test failure, and not a failure when
the integration runs.

### 3.4 Train IDs are not numbers

Trenton's board gives Amtrak `A79` and SEPTA trains together with NJ Transit
trains. `trainID` is a string. Alert matching (§6.3) must accept IDs that are
not numbers, and must not assume that each board row is an NJ Transit train.

### 3.5 Station names, and why the official list is not a simple list

`getTrainScheduleStationsRailForDV` is the official list of names. **Both** the
board and the trip planner accept its `title` values. That is why we can use
it as the only source of names. Use the names exactly. Do not make names
yourself.

The list has two problems.

**It has extra names for some stations, so `title` is not a unique key.** 177
rows give 167 different stations. Seven `pentaStationID` values have more than
one title:

```
NY -> New York Penn Station | NY Penn Station | Penn Station New York
NA -> EWR Newark Airport Station | Liberty International Airport
      Newark Airport Rail Station | Newark Liberty International Airport
AM -> Aberdeen Matawan Station | Matawan Station
UV -> Montclair State University Station | MSU Station
OL -> Mount Olive Station | Mt. Olive Station
PH -> 30th Street Station Philadelphia | Philadelphia 30th Street Station
```

The config flow must remove duplicates by `pentaStationID`. If it does not,
the list shows New York Penn three times. `pentaStationID` (`RT` = Short Hills,
`NY` = NY Penn, `HB` = Hoboken Terminal, `ST` = Summit) is the stable key for
unique IDs and the identity that the entry stores. Titles are only for display,
and NJ Transit can change their words.

**The end of a name does not follow a rule.** Most titles end in `Station` or
`Terminal`, but `MetLife Stadium`, `Liberty International Airport` and
`Penn Station New York` do not. Never make a name by adding ` Station`.

For names that are not in that list, each query and each station acts
differently. So no code must depend on these names:

- The board accepts names that are almost correct. `Short Hills`,
  `Short Hills Station`, `NY Penn Station` and `Penn Station New York` all
  work. A name that it does not know returns `null`.
- The trip planner does not accept names that are almost correct, and it is
  not consistent: `Hoboken`, `Hoboken Station` and `Hoboken Terminal` all work,
  but `Short Hills` alone fails.
- The planner *output* uses a third form (`SHORT HILLS`) in leg descriptions.
  That is display text. Never send it back as input.

**A wrong name and a real "no service" result give the same general error**
("unable to find trips"). This is the worst problem in the API. If code hides
this error, users get no message in exactly the case that they report.
`getTripPlannerAlternates(title:)` changes a name that is almost correct into
official locations near it, with distances. Use it to recover.

Do not use `getTrainStations`. Its `<stopId>_<LINE>` abbreviations need
duplicates removed, and it has the null problem of §3.1.

### 3.6 Times are clock times as text

`departureDate` is `"8:25 AM"`, with no date, no time zone and no offset. The
code assumes `America/New_York` and must handle times after midnight: a board
that the code gets at 23:50 with `"12:05 AM"` is about the next day.

### 3.7 Status values are not consistent

Values seen on the board: `"in 21 Min"`, `"in 4 Min"`, `""`, `"Cancelled"`,
`"CANCELLED"`. Values seen in the stop list: `"BOARDING"`, `"Late"`.

The same state has different case. The values are not documented, and we
assume that the list is not complete. **Result:** compare without case and put
the value into an enum. Keep the original string on the entity. Use
`TrainStatus.UNKNOWN` for values that you do not know, and keep the original
value. Never raise an error.

### 3.8 There is no arrivals data, and the track is shown late

DepartureVision shows departures only, and so does this API. No operation that
we found returns arrivals. The extractor's root-field search looks for
`Arrival` (`DOMAIN_RE` in `scripts/extract_ops.py`) and finds nothing. So
NJ Transit does not have this data in the product; it is not a gap in our
extraction. (This is true only for the pages in `PAGES`; see §2.)

You can still estimate arrival *times*. `getTrainStopList` gives all the stops
of a train. The boards at Newark Penn (NEC / NJCL) and at Newark Broad Street
(M&E / Montclair-Boonton) together show almost every NJ Transit train to New
York Penn, for two requests. But you cannot get the arrival **track** at all.
`getTrainStopList` has no track field (§2.2), and a station's board gives a
track only for departures. **Result:** you cannot use this API to build a model
of "which track has a train on it, and until when". You cannot guess the track
from where the arriving train goes — *from the website*. The vehicle feed of
the RailData source has this data (§2.9).

The track is also shown late, and this changes from station to station. We
measured on 2026-08-04 with a poll of one board every 60 s:

```
09:11:42 PM  3289@+11m trk=-  st=-
09:12:37 PM  3289@+10m trk=1  st=All Aboard
```

At New York Penn, which is a terminal, `track` is empty and there is no
`status` for each row until about **10 minutes before departure**. Then both
show at the same time. In a sample at other stations on the same evening, New
York Penn had a track on 0 of 19 rows, Short Hills on 16 of 16, and Newark
Penn on 19 of 19. **Result:** at a terminal, a missing track is normal. Do not
treat it as an error or as missing data. A prediction of the track is useful
only in the 20 to 30 minutes before the board shows it.

A terminal also shows **no lateness at all**. In 57 recorded New York Penn rows
on 2026-08-05, `status` was only `""` or `BOARDING`. `delay_minutes` was null
for all rows. This includes train 6359, which the alert feed called cancelled
at the same time. A station *on the route* shows `in 21 Min`, because it
counts down to the arrival of the train. A terminal has no arrival to count
down to. **Result:** at an origin terminal, the board tells you "which track"
and "is it boarding", but it cannot tell you "is it late". To know what
happened to a train there, use a different feed: the alert messages (§4), or
the same train's row on the board of a station later on the route. This is one
reason why it is useful to record both ends of a commute, although it costs
more requests.

Amtrak rows are on the shared board (`A177`, `A196`, `A639`, `A179`,
`lineAbbreviation` `AMTK`), and they have tracks where the station shows them.
Note that these IDs have letters, and they occur at New York Penn, not only at
Trenton. So code that matches a train ID between two feeds must ignore case,
because the alert feed uses the case of its text. We saw no LIRR rows, but the
sample was late in the evening. Do not assume that there are none.

**Never combine the two railroads when you calculate times.** Over one day at
New York Penn, by railroad:

| | n | p10 | p25 | median | p75 | at T-0 |
|---|---|---|---|---|---|---|
| NJ Transit | 125 | 7.0 | 8.9 | **9.0** | 9.1 | 1% |
| Amtrak | 43 | 0.0 | 6.0 | 13.0 | 14.1 | **16%** |

For NJ Transit, the middle half of the values (the interquartile range) is
inside **1.9 minutes** (Q1 7.9, median 8.8, Q3 9.7, n=236). An early sample of
125 values gave 0.2 minutes. That value was wrong, and we correct it here; we
did not change it without a note. 26% of track postings are less than 8
minutes before departure. That is why `TRACK_OVERDUE_LEAD` changed from 8 to
**6**. We chose eight so that the event would fire for about the slowest
tenth, but with the real spread it fired for the slowest quarter. The p10 is
5.7 minutes, so six is where the slowest tenth starts.

The track posting is still a regular process, not only a tendency. That is why
a change from it has meaning. See §7.3. Amtrak works in a different way. On
average it shows the track later, and for a sixth of its departures it shows
the track only in the minute of departure. A value calculated from both
railroads is correct for neither. An earlier "median 9.0 minutes" in this
document combined both, and it was correct only by chance.

### 3.9 You can get station coordinates from the trip planner

You cannot get them from the station list.
`getTrainScheduleStationsRailForDV` selects only `title`, `pentaStationID` and
`accessible`. §3.1 tells you why you cannot add fields to it.

The trip planner gives them. Some of the site's operations (§2) use latitude,
and one of them gives coordinates directly:

```graphql
query TripPlannerAlternates($title: String!, $_latLong: String) {
  getTripPlannerAlternates(title: $title, _latLong: $_latLong) {
    title
    distance
    latitude
    longitude
  }
}
```

When you give it a station title, it returns that station at `0.0 miles`,
with the stations near it, and with coordinates:

```
Short Hills Station     40.725249, -74.323751   (0.0 miles)
New York Penn Station   40.750051, -73.992358   (0.0 miles)
```

`getTripPlannerGoogleAddress(title:)` gives the same location to within about
two meters. But it clearly sends the request to Google geocoding: it gives
answers for addresses that are not stations. Use the alternates operation,
which returns NJ Transit's own station records.

**Use the row with the exact title, never the first row.** In a sample from
the official list, 25 of 26 titles came back at `0.0 miles`. The exception was
`Secaucus Junction Lower Level`, which is an extra name for one level of a
station (§3.5). It did not give an error. It returned Hoboken Terminal and
Lincoln Harbor, two to three miles away. If the code used `rows[0]`, it would
have put Secaucus in Weehawken with no error. If the code matches the title
exactly, it gets a clear "not found".

**Result:** the code can find where a station is, with one request for each
station, and keep the result. With this, location features work without asking
the user to draw a zone by hand.

## 4. Repository layout

```
custom_components/njtransit/
├── __init__.py           # setup/unload, coordinator wiring
├── manifest.json
├── config_flow.py
├── const.py
├── coordinator.py
├── entity.py             # shared base, destination filtering
├── sensor.py
├── binary_sensor.py
├── calendar.py
├── event.py              # single changes to a train (§9)
├── diagnostics.py
├── strings.json
├── brand/                # generated icons, NJ Transit's official logo
├── translations/en.json
├── sources.py            # which API an entry reads, and the client for it (§2.9)
├── raildata_store.py     # HA storage for the RailData client's token and schedules
└── api/                  # NO Home Assistant imports — see §4.1
    ├── __init__.py
    ├── source.py         # the RailSource protocol that both clients implement
    ├── client.py         # website transport, error handling
    ├── exceptions.py
    ├── queries.py        # operations copied exactly from §2
    ├── models.py         # frozen dataclasses
    ├── parsing.py        # time, status, crowding, train numbers from text
    ├── raildata.py       # RailData transport: tokens, limits, station codes (§2.9)
    ├── raildata_parsing.py
    └── circuits.py       # track circuit → platform, for each station
tests/
├── fixtures/             # recorded responses, incl. 2026-08-03 disruption
scripts/
├── extract_ops.py        # get the operations again from the site bundles (§2)
├── generate_brand.py     # make brand/ again
├── collect_raildata.py   # record the circuit feed and the Penn board together (§2.9)
├── signal_accuracy.py    # measure the signaled platform against the board (§2.9)
└── weekly_report.py      # run signal_accuracy each week, keep the results
hacs.json
```

### 4.1 Why the client is in this repository

The client is part of this repository and is not a separate package. This was
a decision. **This integration is not for Home Assistant Core**, so the Core
rule that API clients must be in a separate published package does not apply.
`api/` stays in this repository.

We keep the layering below anyway, because it is useful. You can test the API
code, which we found by examining the website, without a Home Assistant
fixture. A standalone script can check the problems in this document against
the live endpoint. We do not submit to Core because the endpoint is private
and not documented. That is not a reason for lower quality than Core requires.

So that the client can move to a separate package without a rewrite: `api/`
must not import `homeassistant`. It must use an `aiohttp.ClientSession` that
the caller gives it, and not get the one from Home Assistant. It must raise its
own exception types. A test examines all files in `api/` for `homeassistant`
imports.

## 5. API client design

### 5.1 Transport

```python
class NJTransitClient:
    def __init__(
        self, session: aiohttp.ClientSession, *, timeout: float = 30.0
    ) -> None: ...
    async def system_status(self) -> tuple[SystemAlert, ...]: ...
    async def departures(self, station: str) -> DepartureBoard: ...
    async def stations(self) -> tuple[Station, ...]: ...
    async def train_lines(self) -> tuple[RailLine, ...]: ...
    async def scheduled_trips(
        self, origin: str, destination: str, on: date | None = None
    ) -> tuple[ScheduledTrip, ...]: ...
```

The methods return collections as tuples. All code after them treats the
result of one poll as data that does not change. If a coordinator gave out a
list that can change, an entity could change shared data.

An earlier draft of this sketch also had `stop_list` and `nearest_stations`.
`nearest_stations` still does not exist, and that is correct. It is for a
feature that is not in v1 (§1), and client methods for work that nobody does
only add code with no tests. `STOP_LIST` was the same until we built the
progress feature for one train. Now `train_run(train) -> TrainRun` uses it, and
raises `NJTransitNotFoundError` when the train is not running.

A shared `_execute(operation, query, variables)` handles:

- HTTP status that is not 200 → `NJTransitConnectionError`
- `{"status":400,"message":"Malformed request"}` (from the WAF, not a GraphQL
  response) → `NJTransitRequestError`
- `data.errors[]` is present → `NJTransitAPIError` with the first message
- `data.<field>` is `null` → `NJTransitNotFoundError` (this is how the API
  reports an unknown station)

### 5.2 Exceptions

```
NJTransitError
├── NJTransitConnectionError    # transport; retryable
├── NJTransitRequestError       # WAF / malformed; NOT retryable, indicates a client bug
├── NJTransitAPIError           # GraphQL errors; likely upstream schema change
├── NJTransitNotFoundError      # null payload; e.g. unknown station
├── NJTransitAuthError          # RailData rejected the credentials; NOT retryable (§2.9)
└── NJTransitQuotaError         # RailData daily limit; retryable after midnight
```

Coordinators change `NJTransitConnectionError` to `UpdateFailed`. They change
`NJTransitRequestError` and `NJTransitAPIError` to `UpdateFailed` and also log
a warning, because these errors show that NJ Transit changed the endpoint.
`NJTransitAuthError` becomes `ConfigEntryAuthFailed`, which starts the reauth
flow and does not try again.

### 5.3 Models

```python
class TrainStatus(StrEnum):
    ON_TIME = "on_time"
    DELAYED = "delayed"
    CANCELLED = "cancelled"
    BOARDING = "boarding"
    ALL_ABOARD = "all_aboard"
    DEPARTED = "departed"
    UNKNOWN = "unknown"


class CrowdLevel(StrEnum):
    LIGHT = "light"
    MODERATE = "moderate"
    HEAVY = "heavy"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Car:
    number: str
    color: str  # raw hex, kept
    level: CrowdLevel


@dataclass(frozen=True)
class Departure:
    train_id: str  # can be non-numeric (§3.4)
    scheduled: datetime  # tz-aware, America/New_York
    destination: str
    line: str
    line_abbreviation: str
    track: str | None
    status: TrainStatus
    status_raw: str  # always kept
    status_text: str  # calculated: "Cancelled" / "22 min late" / "On time" / ""
    delay_minutes: int | None
    inline_message: str | None
    cars: tuple[Car, ...]  # empty when capacity is missing (§2.3)


@dataclass(frozen=True)
class DepartureBoard:
    station: str
    departures: tuple[Departure, ...]
    banner_message: str | None
    fullscreen_message: str | None


@dataclass(frozen=True)
class SystemAlert:
    line_abbreviation: str
    message: str
    message_html: str | None  # msg_richtext
    url: str | None  # msg_url
    service: str  # "Rail" | "Light Rail" | "Bus"
    is_advisory: bool  # advisoryAlert == "1"
    train_ids: frozenset[str]  # taken from the message text (§6.3)


@dataclass(frozen=True)
class Station:
    title: str  # exactly what the board expects (§3.5)
    penta_id: str  # stable identifier, e.g. "RT"
    accessible: bool | None
```

We found the meaning of `advisoryAlert` (`"0"` = live problem, `"1"` = planned
advisory) from the data. It is not documented. It was the same in all the
samples that we saw.

## 6. Parsing rules

### 6.1 Departure time

For the board value `"8:25 AM"` and the time `now` when the code got the board
(America/New_York):

1. Read it as a time of day with no time zone.
2. Add `now.date()`.
3. If the result is more than 3 hours before `now`, add one day (the time is
   after midnight).
4. Add the time zone with `zoneinfo`, and use `fold` for daylight saving time.

The code uses a 3-hour period and not a simple `< now` comparison, so that it
accepts trains that left a short time ago. Changes to and from daylight saving
time give local times that occur twice, or do not occur, two times a year. For
a time that occurs twice, use the first one and log at debug level.

### 6.2 Delay

A board `status` such as `"in N Min"` counts down to the *real* departure.
`departureDate` is the *scheduled* time:

```
delay_minutes = round(((now + timedelta(minutes=N)) - scheduled).total_seconds() / 60)
```

Change values less than 0 to 0. When `status` is empty, the delay is `None`,
not 0. This difference is important: empty means "no live data yet". This is
normal for departures more than about an hour away.

There is no structured value to use instead. `realtime.adherence` would do
this, but it is null on all legs (§2.4). This calculation is the only delay
data that we have.

### 6.3 Train numbers from alert text

Forms seen:

```
M and E train 6612, the  7:44 AM arrival into PSNY, is up to 15 minutes late ...
Update: M and E train #6607, the 7:07 AM departure from PSNY, ... is up to 25 minutes late ...
M and E train #6324, the 8:54 AM departure from Summit, ... is cancelled ...
```

Note these things: the `#` is not always there; there are two spaces in one
place; one message starts with `Update:`. Also, one message can name a
*replacement* train ("Please take train #7877"). Find all matches of
`r'\btrain\s+#?(\w{1,5})\b'`. Then remove all matches after the words "Please
take", so the code does not report replacement trains as disrupted.

This is a guess from text, so it is not always correct. It must never raise an
error. A message that gives no train IDs is still a valid alert for a line.

### 6.4 Line matching

`getSystemStatus.abbreviation` → set of `getTrainLines.abbreviation`:

```
MNE  → {MNE, MNEG}      # umbrella covers Morristown + Gladstone
BNTN → {BNTN, BNTNM}    # Montclair-Boonton + Montclair
MNBN → {MNBN, MNBNP}    # Main-Bergen + Port Jervis
NJCL → {NJCL, NJCLL}    # Coast Line + Bay Head
```

All other codes map to themselves. Unknown codes also map to themselves, and
the code logs them at debug level.

**There is a fourth set of line names, on the board.** `lineAbbreviation` is
`M&E`. This is not the alert feed's `MNE`, and it is not in `getTrainLines`.
It is display text, and you cannot use it for matching.

The board's `line` field has full titles, and *these* are the same as
`getTrainLines.title` for twelve of the thirteen rail lines. The exception is
the line that this integration was made for: the board says `Morristown Line`
where `getTrainLines` says `Morris & Essex Line`. So the code does this: first
it looks for an exact title match in `getTrainLines`, then it uses a table with
one entry for `Morristown Line`, and then it stops.

If it stops, **it keeps all alerts.** A line that the code cannot find has no
line filter, so the sensor reports all rail alerts. A missed delay alert is
worse than an extra alert. Also, NJ Transit can change these names at any time
without notice.

### 6.5 Crowding

`#0B6623` → `LIGHT`, `#FFD300` → `MODERATE`, any other value → `UNKNOWN`, and
the `Car` keeps the original hex value. Compare without case. Do not add a red
value until we see one (§2.3).

## 7. Coordinators

There are separate coordinators, so a failure in one does not make the others
empty:

| Coordinator | Query | Interval | Scope |
|---|---|---|---|
| `StaticCoordinator` | `getTrainScheduleStationsRailForDV`, `getTrainLines` | 24h | per hub |
| `RouteCoordinator` | `getTripPlannerSchedule` | 24h, plus on options change | per hub |
| `SystemStatusCoordinator` | `getSystemStatus` | default 120s | per hub |
| `DepartureCoordinator` | `getTrainDepartureScreens` | default 60s | per station |

`RouteCoordinator` requests page after page of `getTripPlannerSchedule` for
the whole service day (§2.6), for each date in the period. It combines the
blocks where `routeType == "C"`. It makes two things:

- the set of train IDs that the destination filter uses (§2.5)
- the full `(train, departure, arrival)` schedule for the calendar (§9)

The period is **today and tomorrow**: about 48 calls each day for each commute.
Tomorrow is important because people ask "what time is my train in the
morning" the night before. Also, because the code queries each date, weekend
and holiday timetables are correct with no extra work.

It updates each day at a time that is not midnight, and when the options
change. If it fails, the destination filter uses only the label text match,
and the calendar keeps old data or has no data. Setup does not fail. This
fallback must exist and must have tests.

### 7.1 Sharing coordinators between entries

Entries are commutes (§8.0), so two or more can have the same origin. Also,
`getSystemStatus` is the same for all commutes. If each entry had its own
coordinators, the integration would poll the Short Hills board two times for
two commutes from Short Hills. So coordinators have keys in `hass.data`, and
the code counts how many entries use each one:

```python
hass.data[DOMAIN] = {
    "status": SystemStatusCoordinator,  # one per HA instance
    "static": StaticCoordinator,  # one per HA instance
    "boards": {"RT": DepartureCoordinator},  # one per origin pentaStationID
}
```

`RouteCoordinator` is for one entry and is not shared, because the station pair
defines it.

Setup adds one to the count and uses a coordinator that already exists. Unload
subtracts one, and stops the coordinator only when the last entry that uses it
unloads. If this is wrong in one direction, there is a leak. If it is wrong in
the other direction, the second entry stops working. So both cases need
tests:

- Unload one of two commutes that share an origin, and assert that the board
  coordinator is still there.
- Unload the second, and assert that it is gone.

The traffic for the two commutes from Short Hills: one board poll every 60 s,
one status poll every 120 s, and two route queries each *day*. If you add the
Hoboken commute to a setup that has NY Penn, it costs one more query each day
and nothing more at each poll.

All responses have a `maxAge: 30` cache value, so 30 s is the smallest
interval that NJ Transit permits. The options flow must not accept a smaller
value.

Each station has its own departure coordinator. So if a user follows the
origin and destination boards, a problem at one station does not make the
other unavailable.

**Shared coordinators are not attached to a config entry.** Home Assistant
attaches a coordinator to the entry that is in setup when the coordinator is
made, and stops the coordinator when that entry unloads. For a coordinator
that many entries share, this is wrong. The first commute in setup made the
alert feed, the reference data and its own board for all commutes. When it
reloaded (for an options change or a reconfigure), all three stopped. The other
commute's entry still showed as loaded, and its sensors were unavailable. We
saw this live on 2026-09-15: one commute was reconfigured at night, and the
other did not work until a reload the next afternoon.

`NJTransitCoordinator(shared=True)` gives `config_entry=None`. The code does
by hand the two things that the attachment would have done:

- The store stops shared coordinators when the last commute releases it.
- When NJ Transit rejects a credential, the store starts a reauth on each
  entry in it (`CoordinatorStore.adopt`), because they all use the same
  credentials.

`async_config_entry_first_refresh` needs an attached entry, so shared
coordinators use `async_first_refresh`, which raises `ConfigEntryNotReady`
itself.

The entry's runtime data remembers the store key that the entry used at setup.
The code does not calculate the key again at unload. A reconfigure changes the
entry's data *before* it reloads the entry, so a key calculated from the new
data would release the wrong store.

### 7.2 We tried to predict the track from history, and stopped

From August to November 2026, a recorder (`track_history.py`) saved each track
that the board showed. The goal was to answer one question with data: can the
board's own history tell which track a train will leave from, early enough to
be useful? It could not, and we removed the recorder and the models. This
section records why, so that nobody asks the question again without new
evidence.

**We set the target before we had the data: 60% top-1 accuracy.** Below that,
a prediction does not change what anybody does on a platform. It also had to
be more than nine minutes before departure to be useful, because that is when
the board shows the track (§3.8: a median of 8.8 minutes before departure,
quartile range 1.9).

**No model was near the target.** We tested eight models that we wrote by hand
(the usual track of the train, by weekday, by time of day, with tracks already
in use removed, the free track, the last track used, and combinations), and
one fitted conditional-logit ranker. We scored them with a leave-one-day-out
test, each week for ten weeks, while the history grew to three times its size.
The best model stayed between **23% and 28%** top-1 for the whole time. The
ranker stayed between **19% and 21%**. When we counted the two tracks at each
island platform as one, the ranker got 35%. The models are often wrong by one
track, the other side of the same platform. But 35% is still far below the
target. More data did not improve any model. That was the question that the
weekly results had to answer: there is a limit, and more data does not help.
The free predictions on nypenn.live got the same score, about 20%.

The reason is in §3.8. At a terminal, the departure track depends on which
train became this train, and where it stopped. All data on the board only
gives hints about that hidden value. The signal feed does not give hints: it
shows where the train really is. That is why §2.9 works where this failed, and
why it replaces this method and does not add data to it.

**What we removed.** The recorder, its 30 days of storage, the diagnostics
export, and the offline models and their scripts. The integration deletes the
recorder's file (`.storage/njtransit.track_history`) at start, one time for
each run. We can remove that cleanup after a few releases. Git history has all
of it. The last commit with the models is the merge of #80.

### 7.3 A late track is the useful signal

A rider gave us this idea, not a model: *"any time I observe a track
assignment not happening by the T-10 minute mark I know I'm in for a rough
commute."*

This is a better question than track prediction, for a clear reason. The
track that a train leaves from depends on which train became this train. §3.8
shows that this API cannot see that. All possible data only gives hints about
a hidden value. But *when* the board shows the track is not a hint. The code
sees it directly, at each 60-second poll, and the process has a quartile
range of 1.9 minutes (n=236).

`event.py` fires `track_overdue` when one of your trains leaves in
`TRACK_OVERDUE_LEAD` (6 minutes, near the measured p10 of 5.7) or less, and has
no track. Two conditions are important:

- **It does not fire for cancelled trains.** They will not get a track, and
  the cancellation already told the user something worse.
- **It fires only if the station shows tracks at all.** The test is "does any
  row on this board have a track". Without this test, a station that never
  shows tracks, or a feed that stops sending the field, would show all trains
  as overdue all the time. The event means "late while other trains get their
  tracks", and that has no meaning where no train has a track.

**It mostly repeats what is already known, and it is a weak warning.**
`assigned_at` is measured against the *scheduled* time. So a train that is
already late always gets its track late. The real question was always whether
a late track tells you something that the delay does not. We measured over 30
days at New York Penn (October and November 2026, 4,679 departures). We read
the results directly from the RailData board, which, unlike the website, does
show lateness at Penn:

```
                                        went wrong (5+ min late, or cancelled)
all trains, track posted >= 6 min out       234 / 3,789     6%
all trains, track posted <  6 min out       288 /   485    59%
on time when posted, track >= 6 min out      15 / 3,515   0.4%
on time when posted, track <  6 min out       4 /   195     2%
```

The 59% comes from the delay. For trains that were still on time when their
track was late, the risk is about five times higher (Fisher p = 0.015). But 191
of those 195 departures had no problem. As an alert, it would be wrong almost
every time, and it finds only 4 of the 19 bad commutes in that group. So we
decided not to build a prediction on it.

We include the event anyway, because it is useful for its own reason. It tells
you that the track is not shown when it should be. That is a fact, although, as
above, it rarely tells you something that the board does not already show.

## 8. Config flow

### 8.0 A config entry is a *commute*, not a station

You can have more than one entry. Short Hills → New York Penn and Short Hills
→ Hoboken can be two entries at the same time. So can entries for the other
direction (New York Penn → Short Hills) for the trip home.

The unique ID is the **pair**: `f"{origin_penta}-{destination_penta}"`, or
`origin_penta` alone when there is no destination. If the key were only the
origin, the second commute would be a duplicate and the flow would stop.

The device name is the pair, for example `Short Hills → Hoboken`. So entity IDs
are like `sensor.short_hills_hoboken_next_departure`, and they stay clear when
some commutes have the same origin.

**The sets of train IDs of two commutes can contain the same trains, and that
is correct.** Checked on 2026-08-03: Short Hills → NY Penn gives
`{411, 480, 6328, 6628}`, and Short Hills → Hoboken gives
`{411, 480, 1652, 3835, 6628}`. Train `411` is a Gladstone train to Summit. You
can use it for both commutes, with a different connecting train. It is correct
that both entries show `411` as the next departure. It is not counted twice.

Because of this, the set of train IDs tells you *which train to get on*, not
the full trip. It does not keep the second leg or the total time. That is
acceptable for v1, which tells you "when do I leave". To show the full trip,
the code must keep the planner trips and not change them into a set. That work
is part of the trip planner work that is not in v1.

### 8.1 Flow steps

**Step `user`**: a menu with `website` or `raildata` (§2.9).

**Step `raildata`**: the user selects the RailData *account* for this commute
(§2.9). If there are account entries, a `SelectSelector` shows them by
username, with an "add a new account" option. If the user selects an account
that exists, the flow goes directly to `commute` (or `_reconfigure`) and uses
no sign-in. If the account is *loaded*, the flow uses its live client. If not,
the flow makes a client from the stored credentials, and that client uses the
token that is already in storage. If there is no account yet, this step goes
directly to `raildata_account`, because there is nothing to select.

**Step `raildata_account`**: username and password for a *new* RailData
account. The flow checks them at once with `authenticate(fresh=True)`.
`Authenticated: False` gives `invalid_auth`. The daily token limit gives
`quota`. If an account entry with the same username already exists, the flow
does not check the password again. It ignores the password that the user
typed and uses that account. The migration uses the same find-or-create rule
(§2.9). To correct a wrong password for an account that exists, use the
reauth of that account, not this form. If the check passes, the flow makes a
new account entry (and sets it up) before it continues to `commute`. So
`commute` does not need to know if the account is new or if the user selected
it from the list.

**Step `commute`**: makes the entry.

1. Get the station list of the selected source, and sort it by `title`.
2. `SelectSelector` for the **origin station**.
3. `SelectSelector` for the **destination** (optional).
4. Check the origin with a board query. `NJTransitNotFoundError` gives
   `invalid_station`.
5. If the user selected a destination, find the set of train IDs (§2.5, or
   the schedule join of §2.9) with the names that the source uses. If the
   source returns no trips, show a warning, but do not stop the flow. Use label
   matching.

For the RailData source, the entry's data stores `account` (the `entry_id` of
the account entry), not a username and password.

Stop with `already_configured` if the origin/destination pair already exists,
for both sources, because the unique ID is the station codes and both sources
use the same codes. To change the source, use the **reconfigure** flow. It
shows the same menu (and the account list, if the new source is RailData).
Then it writes the entry's new `source`, `account` (or removes it) and station
titles, and reloads the entry. The nearest-station suggestion always uses the
website (§3.9), for both sources.

**Options flow:** departure interval, status interval, number of
upcoming-departure sensors (default 3, maximum 10), disruption threshold and
lookahead. The destination is part of the unique ID, so you *cannot* change it
here. To change it, add a new entry.

A RailData *account* entry has no options flow. Its shared status coordinator
polls at the default interval, not at an interval that each commute sets. In
practice this was also true before the account entry existed: only the entry
that made the shared store had its interval used, and now that entry is always
the account.

**Reauth** is for a RailData *account* entry, not for a commute. An
`NJTransitAuthError` from the account's setup, or from a shared coordinator
through the `auth_failed` callback of `CoordinatorStore.adopt`, starts the
reauth of the account entry. `reauth_confirm` asks for that account's
credentials again. When the account reloads, all commutes that refer to it get
the correction (`_async_unload_account_entry` in `__init__.py` reloads all
entries that use the store).

## 9. Entities

One device for each config entry, named for the origin station.

### Sensors

Entities have the name of the **commute**, not of the origin or the line,
because the device is the commute. For Short Hills to New York Penn, that is
`sensor.short_hills_station_to_new_york_penn_station_next_departure`.

| Entity | State | Key attributes |
|---|---|---|
| `<commute>_stops_away` | how far the favorite train is, from `getTrainStopList` | `train_id`, `last_departed`, `next_stop`, `due_at_origin`, `due_at_destination`, `stops_total`, `stops_remaining` |
| `<commute>_train_event` | single changes: cancelled, delayed, track_changed, alerted, line_cancellation | `train_id`, `scheduled`, `destination`, `track`, `status_text`, `delay_minutes`, `previous_track` |
| `<commute>_next_favorite` | next departure whose train is in `favorite_trains` (`device_class: timestamp`) | same as the departure sensors, plus `favorites` |
| `<commute>_next_departure` | next matching departure (`device_class: timestamp`) | `train_id`, `track`, `destination`, `line`, `status`, `status_raw`, `status_text`, `favorite`, `delay_minutes`, `inline_message`, `crowding`, `cars`, `alerts` |
| `<commute>_departure_2` … `_N` | 2nd..Nth matching departure | same |
| `<commute>_delay` | `delay_minutes` of next departure (`duration`, `min`) | — |
| `<commute>_crowding` | `CrowdLevel` of the next departure (`device_class: enum`) | `positions` |
| `<commute>_service_alerts` | count of live alerts on this commute's lines | `messages`, `urls`, `lines`, `train_ids`, `affects_my_trains` |
| `<commute>_planned_advisories` | count of planned advisories | same |

The favorite train list in the options is made from `RouteData.trips`. So it
shows the day's direct trains by departure time, and is not a free-text box.
It keeps `custom_value`, and it adds again each saved favorite that is not in
today's trips. If it did not, a change to the options on a weekend would remove
a weekday train with no warning. If there is no schedule, the list becomes free
text. An option that you cannot set is worse than an option that is not
checked.

**Alert sensors are for each commute, not for each line.** An earlier draft of
this table had `sensor.<line>_alerts`, which was open question §13.3. We chose
"for each commute" for two reasons. You can calculate `affects_my_trains` only
for a specific board. Also, a user with two commutes on the same line wants
each device to have all its own data, and not refer to a shared entity
somewhere else. The cost is that a setup with two commutes on one line has two
alert sensors with almost the same contents. This costs little, because both
read from one shared coordinator.

The sensor still filters by line. It keeps only the alerts for the codes that
it finds from the board's line titles (§6.4). If it cannot find a line, it
reports all rail alerts, not none.

"Nth matching departure" counts in the filtered list. So `departure_2` always
means "the second train that I can take", and not the second row on the board.

**The filter accepts a train if one or both tests pass. Neither test has
priority.** A departure counts if its train is in the set of train IDs (§2.5)
*or* its board label has an important word in common with the destination.
Neither test is complete, so neither test can reject a train alone:

- The planner set finds trips with a change of train that a label match would
  remove, for example the Gladstone train to Summit with a connection.
- The label finds trains that are not in the planner set. This happens when
  that set is old, is not complete, or is from before a timetable change.

It looks simpler to use only the planner set, but that is wrong. It removes
real trains with no warning, and "removes a cancelled train with no warning" is
the exact problem that this integration must prevent. The recorded disruption
shows this: train 6320 has the label `New York` and is cancelled, and one
planner page gives only four trains, and 6320 is not one of them.

The word match ignores `penn`, `station` and `terminal`. If it did not ignore
`penn`, Newark Penn and New York Penn would match each other.

`next_departure` is `unknown` when no matching departures are left (for
example, at night), not `unavailable`. The integration works correctly; there
is no train.

### Binary sensor

`binary_sensor.<origin>_commute_disrupted`, `device_class: problem`. It is on
when **one or more** departures in the next `lookahead` minutes (default 90)
that pass the destination filter:

- have `status is TrainStatus.CANCELLED`, or
- have `delay_minutes >= threshold` (default 10), or
- have a `train_id` that is in a live `SystemAlert.train_ids` for a matching
  line (§6.4)

Attributes: `reasons` (in plain words), `affected_trains`.

The YAML setup cannot do the third test. That is why nobody would have seen the
cancellation of train 6320 that morning.

### Calendar

`calendar.<origin>_<destination>`: one for each commute, from the paged
schedule (§2.6).

One `CalendarEvent` for each scheduled departure:

| Field | Value |
|---|---|
| `start` | scheduled departure from origin (tz-aware) |
| `end` | scheduled arrival at destination — the last `C` leg's `offStopTime` |
| `summary` | `Train 6328 to New York Penn Station` |
| `description` | duration, transfers (`Change at Summit, 9:38 → 9:46`), line |
| `location` | origin station title |
| `uid` | `{entry_id}-{date}-{train_id}` — stable across refreshes |

**The calendar is timetable data, not live data.** The README must say this: a
cancelled train still shows as an event. But events that are inside the
board's live period get their status in the summary
(`CANCELLED — Train 6320 to New York Penn Station`), because both coordinators
are already in `hass.data`. After that period, there is no live data to use.

`async_get_events(start, end)` returns stored events, limited to the period.
**A month view shows events only for today and tomorrow.** This is a real
limit that users can see. It occurs because the API gives 3 trips for each
call: a full month would need about 700 requests. Document this limit and do
not hide it. Do not return an empty list for dates outside the period without
a log message at debug level.

### Diagnostics

Show the last full responses. You do not need to remove anything (there are no
credentials and no personal data). Include the configured stations, the line
matching, and the size of the paged schedule. These are the most likely causes
of bugs that users report.

## 10. Testing

- **Fixtures**: recorded JSON in `tests/fixtures/`, recorded on 2026-08-03 at
  about 08:20 ET during a live M&E disruption. All queries were made in the
  same minute, on purpose, so the tests can compare the two feeds from start
  to end:

  | Fixture | Contents |
  |---|---|
  | `system_status_disruption.json` | 5 MNE alerts (4 live), `#` used in some, `Update:` prefix, a "Please take" replacement |
  | `departures_short_hills_disruption.json` | 19 board rows, 2 cancellations with different case, `capacity` on 5 rows |
  | `trip_planner_short_hills_to_ny.json` | 3 trips, incl. a change at Summit and a PATH alternative |
  | `trip_planner_short_hills_to_hoboken.json` | a second commute from the same origin, to test the shared trains of §8.0 |
  | `stations_rail_dv.json` | 177 stations with `pentaStationID` |
  | `train_lines.json` | 13 rail lines |
  | `planner_day_short_hills_to_ny.json` | **made from observed data, not recorded**: the 51-train service day, used by the fake pager |

  The two feeds show the §1 difference exactly. The alerts name trains `309,
  6311, 6324, 6607`. The board shows `6320` and `6311` as cancelled. **`6320`
  is cancelled on the board and is not in the alert feed.** `6324` and `6607`
  are in the alerts but not on the board, and only `6311` is in both. If a
  change stops `binary_sensor` from turning on for `6320` with these fixtures,
  the change breaks the main purpose of the integration.

  The two planner fixtures test the shared trains of §8.0. NY Penn gives
  `{411, 480, 6328, 6628}`, and Hoboken gives `{411, 480, 1652, 3835, 6628}`:
  three trains in both, one only for NY, and two only for Hoboken. Assert that
  two entries made from these have different entity sets, and that both
  correctly show `411`.
- **Parsing tests**: tables of cases for §6: daylight saving time changes,
  times after midnight, train IDs that are not numbers, empty status, the
  "Please take train #NNNN" exclusion, and unknown crowding colors.
- **Paging tests** (§2.6): recorded planner responses drive the loop, so it
  needs its own fixtures: all 24 calls for one date. Test a page that does not
  move forward (all three trips leave at the same time, so the +30 min guard
  is used), the maximum number of loops, and a failure in the middle that gives
  only part of the day. Assert that the Short Hills → NY Penn data gives 51
  trains, not 4. That number is the test for the §2.6 bug.
- **Calendar tests**: event start and end from `offStopTime`, a `uid` that does
  not change after an update, dates outside the period, and the cancelled-train
  prefix in the summary inside the board period.
- **Client tests**: `AiohttpClientMocker`, from `pytest-homeassistant`, for
  each error path in §5.2, mainly the WAF response that is not GraphQL.
- **Config flow tests**: full coverage, including `invalid_station` and the
  stop for a duplicate.
- **Layering test**: no `homeassistant` import in `api/` (§4.1).
- **Snapshot tests**: `syrupy` for entity state, as Core does now. Ask for
  `HomeAssistantSnapshotExtension` explicitly. Do not use whichever `snapshot`
  fixture loads last: syrupy and pytest-homeassistant both register one, and
  the order in which plugins load is not the same in all environments. If this
  is wrong, the tests pass on your computer and fail in CI, with all snapshots
  reported as missing.
- **Coverage**: the minimum is 97%, and it is 98% now. This is lower than the
  100% that `pyschlage` uses, on purpose. A Home Assistant integration has
  lifecycle branches that cost more to test than they are worth. `.coveragerc`
  gives the reasons.

## 11. Project files

- `manifest.json`: `iot_class: cloud_polling`, `config_flow: true`,
  `integration_type: service`, `categories: ["vehicles_transport.public_transport"]`,
  `connectivity: ["cloud"]`, no `requirements` (the client is in this
  repository), `codeowners: ["@dknowles2"]`
- `hacs.json`: `{"name": "NJ Transit", "country": "US", "render_readme": true, "homeassistant": "2026.7.0", "hacs": "1.34.0", "zip_release": true, "filename": "njtransit.zip"}`
- CI: ruff, mypy, pytest + coverage minimum, hassfest, HACS validation
- `custom_components/njtransit/brand/`: icons that Home Assistant serves
  directly, so we do not need a pull request to `home-assistant/brands`.
  `scripts/generate_brand.py` makes them from `scripts/njtransit_mark.svg`,
  NJ Transit's official logo. It is their trademark, and the README disclaimer
  says so.

## 12. Risks

**The endpoint is private and not documented.** Introspection is off, a WAF is
in front of it, and NJ Transit has not promised to keep it the same. It can
change at any time. What we do about it: the fixed fixtures make a change into
a test failure; small field selections prevent the §3.1 problem; and
`scripts/extract_ops.py` gets the site's operations again when needed. This is
still the largest risk, and the README must say so.

NJ Transit also has an official developer API that needs registration. We
examined it. It has all the data except coordinates, and it is now the second
source (§2.9). It is more reliable. If the website changes and the default
source stops working, use it.

## 13. Open questions

1. ~~Test `getTripPlannerSchedule.realtime`~~: **answered on 2026-08-03, see
   §2.4.** It is null for rail and for bus, and we cannot use it. The
   calculations stay.
2. Should the destination accept more than one value (for example, New York
   *or* Hoboken)? §2.5 makes this easy: combine the train-ID sets from two
   planner queries.
3. ~~Alert entities for each line, or one entity with a line attribute?~~:
   **answered by the code, see §9.** Neither. Alert sensors are for each
   *commute*, and filter by that commute's lines inside the sensor. You can
   calculate `affects_my_trains` only for a specific board, and that decided
   it.
4. Do all boards have a limit of 19 rows? This was true for Short Hills, Summit
   and Trenton. That suggests a fixed limit, so the board cannot show more than
   about two hours ahead.
5. Does `dropOff` on stop-list entries mean that the train only lets
   passengers off at that stop? It was empty on all rows in our samples.
6. Does the set of train IDs need a different version for weekends and
   holidays? `RouteCoordinator` queries each date for today and tomorrow, so
   this should work with no extra code. But we only think this; we did not
   watch it on a real weekend or holiday. This question stays open until
   someone confirms it on a running installation.
