# NJ Transit for Home Assistant

<!-- ha-marketplace:exclude-start -->
[![HACS Custom][hacs-shield]][hacs]
[![Build and Test][build-shield]][build]
<!-- ha-marketplace:exclude-end -->

A Home Assistant integration that shows NJ Transit rail departures and service
alerts for one commute: a trip from one station to another.

> [!WARNING]
> By default this integration reads from the private GraphQL endpoint that the
> njtransit.com website uses. NJ Transit does not publish or document that
> endpoint, and it does not promise to keep it the same. It can stop working
> at any time. See [Reliability](#reliability).
> If you have an NJ Transit developer account, you can use NJ Transit's
> documented [RailData API](#choosing-a-data-source) instead.

## Contents

- [Why a commute, not a station](#why-a-commute-not-a-station)
- [Installation](#installation)
- [Configuration](#configuration)
- [Choosing a data source](#choosing-a-data-source)
- [Options](#options)
- [Entities](#entities)
- [Automation examples](#automation-examples)
- [The departures card](#the-departures-card)
- [Dashboard notes](#dashboard-notes)
- [Reliability](#reliability)
- [Troubleshooting](#troubleshooting)

## Why a commute, not a station

Each config entry is an **origin and a destination**, not one station. This
lets the integration tell you whether your commute has a problem, not only
what is on the departure board.

This matters because **each NJ Transit feed has problems that the other one
does not show.** During a recorded disruption on the Morris & Essex lines, the
alert feed named trains 309, 6311, 6324 and 6607. At the same time, the
departure board showed train 6320 as cancelled, and no alert mentioned it. If
you watch only one feed, you miss real problems. This integration matches the
two feeds by train number. That is the main reason it exists.

Commutes that start at the same station share one request to the departure
board. If you add `Short Hills → New York Penn` and `Short Hills → Hoboken`,
the integration still sends one board request each interval, not two.

### Which trains count

The "next usable train" is not always the first train on the board. A
departure counts if **one or both** of these are true:

1. The trip planner says that the train goes from your origin to your
   destination.
2. The destination text on the board has an important word in common with your
   destination.

One of the two is enough. This is on purpose. The trip planner data can be out
of date, and it would have removed the cancelled train 6320 — the problem
this integration is meant to catch. The destination text alone misses trips
where you change trains.

The integration shows **only direct trains**, where you stay on one train for
the whole trip. For example, a train marked "Hoboken" can get you to Penn
Station if you change at Newark Broad Street. But the board cannot tell you
that you must change, or where. A row that shows a different destination from
yours is worse than no row. For Short Hills → New York Penn, there are about
23 direct trains a day, and 18 more that need a change.

If no direct train runs between your two stations at any time of day, the
integration shows the trains that need a change. An empty board would look
like "no trains", when the true answer is "no direct trains".

<!-- ha-marketplace:exclude-start -->
## Installation

### Home Assistant Marketplace (2026.11+) / HACS

[![Open your Home Assistant instance and open a repository in the Marketplace or HACS.][marketplace-shield]][marketplace-repo]

Or add it manually:

- **Marketplace (Home Assistant 2026.11+):** Settings → **Marketplace** → **Add from link** → `https://github.com/dknowles2/ha-njtransit`, category **Integration**, then install **NJ Transit**.
- **HACS (Home Assistant before 2026.11):** HACS → ⋮ → **Custom repositories** → add `https://github.com/dknowles2/ha-njtransit`, category **Integration**, install **NJ Transit**, then restart Home Assistant.

### Manual

Download `njtransit.zip` from the [latest release][releases]. Extract it into
`config/custom_components/njtransit/`, then restart Home Assistant.

The archive extracts the files directly, with no extra folder. The file
`manifest.json` must be at `config/custom_components/njtransit/manifest.json`.
<!-- ha-marketplace:exclude-end -->

## Configuration

[![Open your Home Assistant instance and start setting up a new integration.][config-flow-shield]][config-flow]

Settings → Devices & Services → **Add Integration** → **NJ Transit**.

Choose a [data source](#choosing-a-data-source). Then select an **origin**
and, if you want, a **destination**. To add more commutes, add the integration
again for each one. This includes the return trip home.

Station names come from NJ Transit's own list, and the integration must use
them exactly as written. Most names end in `Station` or `Terminal`, but
`MetLife Stadium` and `Penn Station New York` do not. Setup shows the names in
a list, so you do not type them.

**Setup suggests a station.** The origin list starts with the rail station
that is nearest to your Home Assistant home location. This is only a
suggestion. You must still select a station, and all 167 stations are in the
list. If your home location is not set, or the search fails, setup shows no
suggestion and gives no error. A helpful extra must never stop you from
completing setup.

The station list does not include coordinates, and the integration cannot get
them from it. SPEC 3.1 explains that if you ask for `latitude` in that list,
the whole response comes back empty. The nearest-station search is a different
request. You give it a location, and it gives distances in feet. It does
**not** sort the results: a reply recorded on the Short Hills platform lists
Millburn first. See SPEC 3.9.

### Omitting the destination

An entry with no destination shows the **whole departure board** for the
station, with no filter, and has no calendar. Use this for a station that you
travel through but do not commute from. You cannot change the destination of
an entry after you create it. To use a different destination, add a new
commute.

## Choosing a data source

The first step of setup asks which API to use. Both give the same departures,
alerts, stop lists and calendar. The entities are the same for both.

| | njtransit.com | RailData API |
|---|---|---|
| Account | none | free developer account from [developer.njtransit.com](https://developer.njtransit.com/registration) |
| Status | private and not documented; can change at any time | documented, with versions |
| Track at New York Penn | when the board shows it, about 10 min before departure | **also from the signal system, about 20 min before departure** |
| Planned advisories sensor | has data | always 0 — the feed has only live messages |
| Service alert poll interval | set per commute (default 120 s) | fixed at 120 s for each account, shared by all its commutes |
| Trips with a change of train | shown where no direct train runs | not available; such a commute uses destination-text matching only |

**The signal track is the main reason to use RailData.** At New York Penn,
RailData's vehicle feed tells which section of track each train is on. The
integration converts the track sections at Penn's platforms to platform
numbers. For about two thirds of departures, the train is at its platform
before the board shows the track. The median is about 20 minutes before
departure; the board's median is 10. Over several days of comparison, the
signal and the board agreed 229 times out of 231. The departure sensors show
this value as `signaled_track`, and `track_source` tells you which value is
current. The integration decodes only New York Penn at this time. For other
stations the value is `null`.

RailData limits how many calls you can make: ten sign-ins a day, five schedule
downloads a day, and 40,000 live-data calls a day. The integration keeps the
sign-in token and each station's daily schedule in Home Assistant's storage,
so a restart does not use them again. Two commutes on the same account share
all of this. One board request each minute, plus the signal feed, is fewer
than 3,000 calls a day.

**A RailData account is a separate entry.** The first time you choose RailData
for a commute, setup asks for a username and password. After that, when you
add another commute on the same NJ Transit account, setup shows the account in
a list and does not ask again. Settings → Devices & Services → NJ Transit
shows the account entry next to your commutes. The account entry holds the
credentials and the shared connection, and it has no entities. If you remove
the account entry, no commute can use that account. If a commute uses an
account that you removed, or that has not loaded yet, the commute shows a
"not ready" error and tries again. It does not crash. When the account is
available again, the commute starts to work again.

To change the data source of a commute, open the entry and select
**Reconfigure**. The stations and options stay the same; only the data source
changes. If you change to RailData, you use the same account list as when you
add a commute. If NJ Transit later rejects the stored password for an account,
Home Assistant asks for a new password on the **account** entry. When you
correct it there, all commutes on that account start to work again. You do not
need to correct each commute.

The nearest-station suggestion at setup, and the
`origin_latitude`/`origin_longitude` attributes, always come from
njtransit.com, for both data sources. RailData does not publish coordinates.
This is one anonymous request for public data, not a feed that the
integration reads again and again.

## Options

Settings → Devices & Services → NJ Transit → the entry → **Configure**. Each
commute has its own options, so the morning and evening trips can be
different.

| Option | Default | Range | Notes |
|---|---|---|---|
| Departure board poll interval | 60 s | 30–3600 | NJ Transit keeps the same data for 30 s; a shorter interval gives no new data |
| Service alert poll interval | 120 s | 30–3600 | `njtransit.com` only; RailData reads alerts for each account every 120 s |
| Upcoming departures to show | 3 | 1–10 | Number of `departure_*` sensors |
| Delay before disrupted | 10 min | 1–60 | How late a train must be to count as a disruption |
| Lookahead | 90 min | 15–240 | The disruption sensor ignores departures later than this |
| Favorite trains | none | — | Select from the day's direct trains, shown by departure time |

When you change most options, the entry reloads, and the entities are
`unavailable` for a few seconds. **Favorite trains is different.** The
entities read it directly, so the change starts at once and no entity becomes
unavailable.

**If you get alerts that you do not want, change Lookahead first.** At 90
minutes, the disruption sensor reports on trains that leave up to an hour and
a half from now. During your commute, those can be trains that you were never
going to take.

## Entities

In the names below, `<commute>` is the entry title in lowercase with
underscores, for example `short_hills_station_to_new_york_penn_station`.

### `binary_sensor.<commute>_commute_disrupted`

`device_class: problem`. **This is the most important entity.** It is on when
one or more of these is true for a departure in the lookahead period:

1. The board shows a train as cancelled.
2. A train is late by the delay threshold or more.
3. A live alert names a train.

The departure board alone cannot give you the third. The alert feed alone
cannot give you the first.

| Attribute | Description |
|---|---|
| `reasons` | A list in plain words, for example `Train 6320 (8:12 AM) is cancelled` |
| `affected_trains` | The train IDs in those reasons |
| `upcoming_trains` | All trains in the lookahead period |
| `delay_threshold` | The delay threshold that you set, in minutes |
| `lookahead_minutes` | The lookahead period that you set |

Use `reasons` in your automations. See
[Automation examples](#automation-examples).

### `sensor.<commute>_next_departure`, `sensor.<commute>_departure_2`, …

`device_class: timestamp`. The state is the scheduled departure time as a full
timestamp, so `as_timestamp()` and "in 5 minutes" displays work.

The number in the name always means the same thing: `departure_2` is the
second train that you can take. It is not the second row on the board.

When no more trains run today, the state is `unknown`, not `unavailable`. The
integration is working; there is no train.

| Attribute | Description |
|---|---|
| `train_id` | A **string**, not a number. Trenton's board includes Amtrak IDs such as `A79` |
| `destination` | The destination text shown on the train, for example `New York -SEC` |
| `line` | For example `Morristown Line` |
| `track` | The platform that the board shows, or `null` until it has one |
| `signaled_track` | The platform where the signal system last showed the train, or `null`. Kept while the train does not move, and cleared if it moves away. RailData source and New York Penn only. See [Choosing a data source](#choosing-a-data-source) |
| `track_source` | `board` when the board shows a track, `signaled` when only the signal system does, `null` when neither does |
| `status` | One of: `on_time`, `delayed`, `cancelled`, `boarding`, `all_aboard`, `departed`, `unknown` |
| `status_raw` | The board's own text, for example `in 21 Min`. Empty until there is live data |
| `status_text` | One phrase for the status and the delay. See below |
| `delay_minutes` | How many minutes late, or `null` when this is not known |
| `inline_message` | A note about this train from the board |
| `crowding` | The most crowded level of all the cars in the train |
| `cars` | The number, position and crowding of each car |
| `alerts` | Alert messages that name this train |

**Show `status_text` in your displays.** `status` and `delay_minutes` are
separate, and you need both. `status` cannot tell you *how* late the train is,
and `delay_minutes` is `null` for a cancelled train:

| `status` | `delay_minutes` | `status_text` |
|---|---|---|
| `cancelled` | any value | `Cancelled` |
| `delayed` | 22 | `22 min late` |
| `boarding` | `null` | `Boarding` |
| `on_time` | 0 | `On time` |
| `on_time` | `null` | `""` |

When there is no live data yet, `status_text` is empty, not `On time`. This is
normal for departures more than about an hour away. **If nothing is known,
that does not mean the train is on time.** This is also why `delay_minutes`
can be `null`.

### `event.<commute>_train_event`

This entity reports single changes that happen to a train. The binary sensor
tells you if there is a problem now; this entity tells you when something
changed. Event types:

| Type | Fires when |
|---|---|
| `cancelled` | A train is cancelled |
| `delayed` | A train becomes late by the delay threshold or more |
| `track_changed` | A train moves to a different track **after** the board showed a track |
| `alerted` | A live alert names a train for the first time |
| `line_cancellation` | A train on your line that you **cannot** use is cancelled, and it was due to run a short time before a train that you can use |
| `track_overdue` | The train leaves in six minutes and there is still no track |

An event fires only when something changes. A problem that continues does not
fire again at each poll. Problems that existed when Home Assistant started do
not fire. If they did, each restart would repeat all of the morning's
problems.

When the board shows a track for the first time, that is not a
`track_changed`. Before then, the board had no track. You need to know when a
train *moves* to a different track, and the event gives `previous_track` and
the new track.

`track_overdue` does what many riders already do. At New York Penn, NJ
Transit shows a track a median of **8.8 minutes** before departure, and the
middle half of the values are inside a range of **1.9 minutes**. The time is
very regular, so riders notice when it is late. A train that still has no
track six minutes before departure is in the slowest ten percent, and nothing
else on the board tells you yet.

It does not fire in two cases. It does not fire for cancelled trains, because
they will not get a track. It also does not fire if the station is not showing
tracks for any train. The event means "late while other trains get their
tracks", and that has no meaning at a station where no train has a track.

We do not know yet if a late track *predicts* a bad commute, or only tells
you about a problem that you can already see. A train that is already late
gets its track late too. The event is useful in both cases. The integration
collects data to answer that question separately.

`line_cancellation` needs more explanation. The integration already reports a
cancelled train that you could have taken. This event is about a cancelled
train that you could *not* take. Its passengers and its stops often move to
your train, so your train must make the stops of the cancelled train. NJ
Transit often sends no alert about this.

This event needs no extra requests. The integration gets the departure board
for each **station**, not for each commute, so it already has those rows. The
destination filter usually removes them. You do not need to set up a second
commute. Each event has `affects_train`, which names your train that runs
after the cancelled one.

This event is a guess, not a fact about your trip. It tells you that the
conditions were there, not that your train was late. For this reason it is a
separate event type and is not part of `commute_disrupted`. That sensor sends
alerts, and this guess would make those alerts less accurate.

Each event includes `train_id`, `scheduled`, `destination`, `track`,
`status_text` and `delay_minutes`, so an automation does not need to look up
the train again.

Use this entity in automations. Do not compare `reasons` yourself.

### `sensor.<commute>_next_favorite`

`device_class: timestamp`. The departure time of the next train **that you
usually take**, not the next usable train.

Set the **Favorite trains** option to a list of train numbers. NJ Transit uses
the same train numbers every weekday. For example, the 7:48 from Short Hills
is 6662 every weekday. Alerts also use these numbers, so the two match
easily.

The state is `unknown` when no favorite train runs again today, and when you
have not set any favorite trains. An empty list means "do not use this
feature". It does not mean "all trains are favorites".

This sensor has the same attributes as the numbered departure sensors, so an
automation can read a train from either one. It also has:

| Attribute | Description |
|---|---|
| `favorites` | The train numbers that you set, in a standard form |
| `origin_latitude` | Latitude of the origin station (not shown if not known) |
| `origin_longitude` | Longitude of the origin station (not shown if not known) |

Each departure sensor also has a `favorite` attribute that is true or false,
so a dashboard can highlight your train in a list.

### `sensor.<commute>_stops_away`

How many stops your favorite train is from your station.

The board tells you when a train is *due*. Only the stop list tells you where
the train **is now**. This is the difference between "the 7:33 is 4 minutes
late" and "the 7:33 has just left Summit, one stop away".

`0` means that your station is the next stop. The state is `unknown` when the
train has already gone past, is not running today, or when no favorite train
is near enough to follow.

| Attribute | Description |
|---|---|
| `train_id` | The train that the sensor follows |
| `last_departed` | The last stop that the train left |
| `next_stop` | The next stop of the train |
| `due_at_origin` | Scheduled time at your station |
| `due_at_destination` | Scheduled time at your destination |
| `eta_at_destination` | Estimated arrival at your destination (`due_at_destination` plus `minutes_late`) |
| `minutes_late` | The most minutes late seen on this trip, or `null` when not known |
| `stops_to_destination` | The number of stops until your destination |
| `on_board` | `true` when the train has gone past your origin and has not yet reached your destination |
| `stops_total` | The number of stops on the whole trip |
| `stops_remaining` | The names of the stops still to come |

This sensor uses **one more request at each poll**, but only while a favorite
train is in the lookahead period. The integration cannot get the stop list
from the board request. To follow every train, it would need one request for
each train. This is why the sensor follows only favorite trains.

You must set **Favorite trains**. If you do not, there is no train to follow.

### `sensor.<commute>_delay`

`device_class: duration`, in minutes. How late the next usable train is.

The state is `unknown` when the board has no live data for that train yet. A
value of zero would say that the train is on time when nobody knows.

### `sensor.<commute>_crowding`

`device_class: enum`: `light`, `moderate`, `heavy`, `unknown`. The most
crowded level of all the cars in the train, so it warns you when any part of
the train is full.

The `positions` attribute gives the level for the `front`, `middle` and `back`
of the train, so you can decide where to sit. Most departures do not have this
attribute, because the board gives car data only for trains that leave soon.

### `sensor.<commute>_service_alerts` and `sensor.<commute>_planned_advisories`

The number of alerts on the lines that this commute uses. Live problems and
planned changes are separate entities because you react to them differently:
for one you leave now, and for the other you remember it for next weekend.

| Attribute | Description |
|---|---|
| `messages` | The alert text |
| `urls` | Links to the full advisories, if there are any |
| `lines` | The line codes that the alerts are about |
| `train_ids` | All trains that the alerts name |
| `affects_my_trains` | The trains from `train_ids` that are on **your** board now |

`affects_my_trains` is the most useful attribute. The disruption sensor uses
it.

### `calendar.<commute>_departures`

The scheduled departures for today and tomorrow, with one event for each
train.

- **Summary** — `Train 6328 to New York Penn Station`. It starts with
  `CANCELLED — ` when the live board shows that the train is cancelled
- **Description** — the scheduled trip time, and `Change trains:` if you must
  change trains
- **Location** — the origin station
- **Start / end** — the scheduled departure and arrival

The calendar is the **timetable**, not live data. A cancelled train still
shows as an event. The summary shows the cancellation only for departures that
are on the live board.

Entries with no destination do not have a calendar.

## Automation examples

### Blueprint: commute disruption alert

[![Import blueprint][import-shield]][import]

The alert automation is available as a blueprint. Use the button above to
import it. Or go to Settings → Automations & Scenes → Blueprints → **Import
Blueprint** and paste:

```
https://github.com/dknowles2/ha-njtransit/blob/main/blueprints/automation/njtransit/commute_disruption.yaml
```

> [!NOTE]
> HACS cannot install this blueprint. A HACS repository has one category, and
> the category of this repository is `integration`. Import it from the URL
> instead. This works for blueprints from any repository.

The blueprint has four inputs:

- The **commute** to watch.
- A **schedule** (optional) for the hours when you travel.
- **Commute days** (optional): on/off entities, for example a
  [Workday][workday] sensor. All of them must be `on`, so you get no alerts on
  holidays and days off.
- The **actions** to run.

Your actions get two variables:

| Variable | Contents |
|---|---|
| `fresh_reasons` | A list of the new problems |
| `commute_name` | For example `Short Hills Station to New York Penn Station` |

A typical notification body is `{{ fresh_reasons | join('\n') }}`.

Make one automation for each direction. To set how late a train must be
before it counts, use the **delay before disrupted** option on the integration
entry. It is not a blueprint input, because the integration uses it to make
`reasons`.

### Blueprint: favorite train Live Activity

[![Import blueprint][import-live-shield]][import-live]

This blueprint shows your next favorite train on the iPhone Lock Screen and in
the Dynamic Island before it leaves. It uses
[Live Activities][live-activities]. You need iOS 17.2 or later and Home
Assistant 2026.7 or later.

First, set the **Favorite trains** option for the commute. This blueprint
reads `sensor.<commute>_next_favorite`, which is `unknown` until there is a
favorite train to show.

The activity appears when the train is inside the lead time. It updates when
the status or track of the train changes, and it goes away after departure.
Each update uses the same `tag`, so updates make no sound.

It shows the train, its track, its status and how full it is:

```
Train 6643 · Track 4 · 12 min late · Filling up
```

With the [RailData source](#choosing-a-data-source) at New York Penn, the
track can be known before the board shows it. Until the board shows it, the
activity shows the signal system's platform with "(likely)", for example
`Track 4 (likely)`. When the board shows the track, the activity removes
"(likely)". If the two are different, the activity always uses the board's
track.

The crowding value comes from the car data on the board, so it needs no
extra requests. But the board gives car data only for trains that leave soon,
so you usually see it only after the countdown starts. When a train is not
crowded, the activity shows nothing. It shows only *Filling up* and *Busy*,
because people stop reading a value that is always there.

The countdown is a `chronometer`, which the phone updates itself. So the
automation does not send an update each minute. It sends an update only when
something changes, and iOS limits how often a Live Activity can update.

**When you are on the train.** When your train leaves, the activity stops the
countdown to departure. It starts a countdown to your arrival, and shows how
many stops are left and the next station. It goes away when you arrive, not a
few minutes after departure.

For this, the blueprint needs the commute's **Stops away** sensor. If you do
not set it, the blueprint finds it from the favorite sensor. It is the only
sensor that has data for this part of the trip. The departure board removes a
train when it leaves, and `sensor.<commute>_next_favorite` has already moved on
to the next favorite train, not the train that you are on.

The blueprint cannot know if you got on the train. Home Assistant does not
know which platform you are on, so the blueprint follows the train that you
were waiting for. If you did not get on, use **Dismiss**.

The arrival time is the scheduled arrival plus how late the train is. The
blueprint calculates this from the stop list only. If the train is late to a
stop, the delay is at least that much. The estimate is never earlier than
this, on purpose. To say that a train will make up time is a guess, and people
use this time to decide if they must run to catch a connection.

**Only during your commute.** If you set a **Commute window** schedule, the
blueprint sends the activity only while the schedule is on. If you leave it
empty, the time of day has no effect.

This and **Only on commute days** are how the blueprint knows a day off from a
commute day. Your location cannot tell it this. On a day when you work from
home, you are at home in the morning. You are also at home on a day when you
*are* about to go to the train. No radius or zone can tell these two apart,
because they are the same place. A schedule for Tuesday to Thursday does
nothing on a Friday.

But a schedule is the same each week, so a Tuesday when you work from home, or
a holiday, is still inside it. **Only on commute days** takes on/off entities,
for example a Workday sensor or a template binary sensor that reads a
work-location calendar. All of them must be `on` for the blueprint to send the
activity. The disruption blueprint has the same input. It also controls the
arrival countdown.

The blueprint also resets the dismissed flag when the window ends. It did
this before the window controlled anything else. If you set a schedule and
expect notifications outside it, note that this has changed.

The window also controls the arrival countdown, so make it long enough for the
whole trip. If the window ends at 10:00, the countdown for a train that
arrives at 10:15 ends at 10:00. In an earlier version, the arrival countdown
ignored the window. That put a countdown on the Lock Screen on a day off. The
integration can see that a train left your station (`on_board`), but not that
you were on it.

**Using your location.** Two optional inputs, **Where you are** (a person or
device tracker) and **Only when you are in one of these** (zones), stop the
activity when you could not use it. If you set neither, nothing changes.

The rule is: *are you in a place from which you could still catch this
train?* This rule solves three different problems:

| Situation | Zones for that automation | Result |
|---|---|---|
| You work from home | Evening: your workplace | You are not there, so there is no evening countdown |
| You are already on the train | Morning: home, or the station | You have left, so there is no countdown to the *next* train |
| You are still in the city late | Evening: your workplace | You are there, so the countdown continues |

The inputs use zones because zones are how *you* tell Home Assistant which
places mean "I could catch this train": home, the office, or an area around
the station that includes the walk to it. Make the morning zone large enough
for that walk, or add a second zone around the station.

**Or do not use zones.** Leave the zones empty and set **How far from the
station still counts**. This is one number: a distance from the origin
station. The integration finds the station's coordinates at setup and shows
them on the favorite sensor.

If you leave it at 0, the blueprint calculates it: half the distance from your
home location to the station, with a minimum of 2. One rule works for both
directions, so there is no separate setting for each direction:

| Direction | Home to station | Calculated radius | Result |
|---|---|---|---|
| Outbound | 0.6 | 2 (the minimum) | Includes home and the walk |
| Return | 17.3 | 8.6 (half) | Includes the whole city, but not home |

The rule uses half the distance because that is the largest radius that
*cannot* include home. So on a day when you work from home, the return trip
sends nothing, and you do not have to choose a number.

The unit is the one that your Home Assistant uses: miles on a US
installation, kilometers in other places. The number box has no unit label,
because a blueprint cannot know your unit. The calculated value uses the same
function, so it is correct for both units. Only a number that you type must
use your unit. (Note: `distance()` gives the unit that your installation uses,
not always kilometers. A station that is 0.99 km away came back as 0.61.)

If you set zones, the blueprint uses the zones and not the radius. Use zones
when a radius cannot describe the places that you want.

The blueprint finds if you are in a zone by your distance from the zone and
the zone's radius. It does not compare the state of a person with a zone name.
A person entity shows `home` for the home zone, but the zone's name for all
other zones. A device tracker does not reliably show either.

**If data is missing, the blueprint always shows the activity.** This is true
if there is no entity, no zone, no coordinates, or a zone that the blueprint
cannot measure because you renamed it. If the blueprint hid the activity when
data was missing, you would not know. The countdown would not appear, and you
would miss the train.

When you are on the train, the location rule does not apply, on purpose. You
are on the train, so you do not need to catch it. Also, the zones that are
useful while you wait are the places where you are not while you ride.

**Trains that you do not usually take.** If you turn on **Follow any train once
your favourites have gone**, the blueprint uses the next departure that goes
to your destination after your favorite trains have left. This is for evenings
when you stay late and your usual train left hours ago. It is off by default.
Without zones, it would show a countdown to some train all day. It works only
while you are in one of your zones, and inside the commute window if you set
one.

**Selecting the phone.** The **Phone** input lists the `notify` entities that
the companion app makes, for example `notify.davids_iphone`. The blueprint
calls the older `notify.mobile_app_davids_iphone` action for the same device.
It gets this name from the entity that you select.

The blueprint must do this. A notify entity's `send_message` accepts only a
message and a title. It has no place for the `data` that holds
`live_activity`, the tag, or the dismiss action. You can *select* the entity,
but the blueprint can only *call* the action. You can also type the action
name directly, so automations made before this input became a list continue
to work.

Note: the app makes both names from the same device name when it registers.
That is why one name is the other with a prefix. If you rename the notify
entity after that, the blueprint cannot find the action, because the action
name does not change.

**Dismissing the activity.** A Live Activity cannot have buttons, and iOS
does not tell Home Assistant when you swipe one away. So the blueprint also
sends a normal notification with a **Dismiss** button. **Press and hold the
notification, then tap Dismiss.** iOS shows the actions of a notification only
when you press and hold it. The notification uses the `passive` interruption
level, so it does not show a banner; it goes directly to Notification Center.
When you dismiss, the activity ends and the blueprint sends nothing more until
the window ends. Without this, a second favorite train that leaves soon after
the one you took would start a countdown while you are on the train.

If you tap the notification once, it opens the dashboard, if you set one. An
earlier version of the notification said "tap to dismiss". Tapping it opened
the dashboard, and it looked like the dismiss did not work. The new text
prevents this.

The blueprint must remember that you dismissed the activity, so it needs an
`input_boolean` helper. The blueprint resets it when the commute schedule
ends, or at 3 a.m. if you do not use a schedule. If you leave this input empty,
there is no button. The activity still appears and still goes away after
departure.

**Opening a page when you tap.** The **Open when tapped** input takes a
dashboard path, for example `/nj-trains/morning`. It is empty by default, on
purpose. A blueprint cannot install a dashboard, so if you set this, your
automation needs a dashboard that you make yourself. If it is empty, a tap
opens Home Assistant at the last page you used, and everything else works the
same.

[`dashboards/trains.yaml`](dashboards/trains.yaml) is a dashboard that you can
copy if you want the tap to open a useful page. See below.

### The departures card

The integration includes a Lovelace card. You do not need to install it: there
is no HACS entry and no resource to add, because the integration serves the
card itself. For this reason the card is always the same version as the
entities that it reads. In **Add card**, it is *NJ Transit departures*.

```yaml
type: custom:njtransit-departures
entity: sensor.short_hills_station_to_new_york_penn_station_next_departure
```

This is the only setting. Set it to any departure sensor of a commute. The
card finds the other entities through the device. So if you rename an entity,
the card does not become empty. The YAML dashboard below has that problem.

The card shows the same data as the dashboard: the minutes until your train
in the largest text on the page; below that, the track, status and crowding;
then how far away the train is and its next stop; then the board. Some
differences:

- **The countdown updates.** A markdown card updates only when an entity
  changes, so its number can be old by up to one poll interval. This card
  calculates the number again every ten seconds.
- **You can tap rows.** Tap the main train or any row on the board to open the
  more-info dialog for that departure.
- **The signal track shows early.** With the [RailData
  source](#choosing-a-data-source) at New York Penn, if the signal system
  shows the train at a platform that the board does not show yet, the main
  train shows `Track 7 (likely)` and the board row shows `7?`. When the board
  shows the track, the card removes the "likely" mark and uses the board's
  number, also if it is different.

**The color of the card shows the worst problem on it.** The top-left corner
has a color: green when all is normal, amber for a delay, and red for a
cancellation or an overdue track. You can see this color from a distance on a
platform, where a small label is too small to read. The color is for the train
that the card shows. If the card already shows a different train because one
was cancelled, the card does not turn red. If it did, it would be red almost
every evening, when something on the board has a problem.

The accent color is `#00953b`. This is the color that the board sends for the
Morristown Line. To use the color of a different line, change only this
value:

```yaml
card_mod:
  style: |
    ha-card { --njtransit-accent: #faa634; }
```

All other colors come from your theme's variables. The label text is mixed
with `--primary-text-color`, so one stylesheet is easy to read in a light
theme and in a dark theme. The mix values come from contrast measurements, and
all of them pass WCAG AA in both themes.

### The Trains dashboard

This is an example dashboard for a phone. It is older than the card. We keep
it because it needs no custom card and it is easy to change. It is made to
read with one hand on a platform, and it does not show everything:

- at the top, why your commute has a problem, and nothing when there is no
  problem
- the minutes until your train, in the largest text on the page
- below that, its track, status and crowding
- how far away the train is now, and its next stop
- the next three departures
- service notices, only when there are some, with notices that name a train
  that you could be on shown first

It opens on the correct commute for the time of day. The first tab, **Now**,
shows the morning commute from 03:00 to 12:00, and the evening commute at
other times. The **Morning** and **Evening** tabs are also there, so you can
see the other direction, and so the Live Activity can link to them. Home
Assistant cannot select a tab by the time of day, so each section of one view
has a [time condition][visibility]. You can do the same with the
[departures card](#the-departures-card):

```yaml
# The first view of the dashboard.
- title: Now
  path: now
  type: sections
  max_columns: 1
  sections:
    - type: grid
      visibility:
        - condition: time
          after: "03:00"
          before: "12:00"
      cards:
        - type: custom:njtransit-departures
          entity: sensor.short_hills_station_to_new_york_penn_station_next_departure
    - type: grid
      visibility:
        - condition: time
          after: "12:00"
          before: "03:00"
      cards:
        - type: custom:njtransit-departures
          entity: sensor.new_york_penn_station_to_short_hills_station_next_departure
```

The dashboard does two things that a list of entities does not do. First,
when your favorite train is not on the board, it shows the next departure. So
it is useful at all hours, not only during the few hours a day when you
commute. Second, if a train leaves in six minutes or less and has no track, the
dashboard shows the track as *overdue*, not "not yet". New York Penn shows
tracks a median of 8.8 minutes before departure, and the middle half of the
values are inside a range of 1.9 minutes. So a track that is not shown by then
is late, not normal. The dashboard shows "overdue" only when other trains on
the board have their tracks. The `track_overdue` event uses the same test.

The dashboard is an example, and the integration does not install it. People
want different dashboards, and the entity IDs are different for each commute.
Copy it into the raw configuration editor of a new dashboard, change the
prefix on the first line of each card, and set the blueprint's **Open when
tapped** input to it. The file's header has the instructions.

The dashboard uses [card-mod][card-mod] for the text sizes and the colored
status labels. Without card-mod, all cards still show, but all text looks the
same.

Note the selector form. card-mod styles can change the contents of a markdown
card only through `ha-markdown $:`. This is because `ha-markdown` is a Lit
element, and its HTML is inside its shadow root. The simple `style: |` form
changes the card, not the markdown in it, and it gives no error when it does
not work.

A markdown card cannot have class names. So the color of a label comes from
the markdown around the backticks: plain `` `code` `` for a normal value,
`**`bold`**` for red, `~~`struck`~~` for amber, and `*`italic`*` for a gray
outline. The CSS removes the line through the struck text. The strikethrough
only selects the color; it does not show.

### Or write it yourself

Trigger on the `reasons` **attribute**, not on the sensor turning on. If a
second train has a problem while there is already a disruption, the sensor is
already `on`, so a state trigger does not fire. When you compare the attribute
values, you also get no notification when a problem ends, because the list
only gets shorter.

```yaml
- alias: NJ Transit - commute disruption alert
  mode: queued
  max: 5
  triggers:
    - trigger: state
      entity_id: binary_sensor.short_hills_station_to_new_york_penn_station_commute_disrupted
      attribute: reasons
  variables:
    previous: >-
      {{ (trigger.from_state.attributes.reasons
          if trigger.from_state is not none else []) or [] }}
    current: >-
      {{ (trigger.to_state.attributes.reasons
          if trigger.to_state is not none else []) or [] }}
    fresh: "{{ current | reject('in', previous) | list }}"
  conditions:
    # from_state is None after a restart and when you run the automation
    # manually. In these cases there is no "new" problem. Without this
    # condition, a restart during a disruption sends the alert again.
    - condition: template
      value_template: >-
        {{ trigger is defined and trigger.from_state is not none
           and fresh | count > 0 }}
    - condition: state
      entity_id: schedule.morning_commute
      state: "on"
  actions:
    - action: notify.mobile_app_your_phone
      data:
        title: 🚆 Morning commute disrupted
        message: "{{ fresh | join('\n') }}"
```

To get alerts for delays of five minutes, change the **delay before
disrupted** option. Do not change this automation, because the integration
uses that option to make `reasons`.

### Announce the next train when you ask

```yaml
- alias: NJ Transit - next train
  triggers:
    - trigger: conversation
      command:
        - when is the next train
  actions:
    - set_conversation_response: >-
        {% set s = states.sensor.short_hills_station_to_new_york_penn_station_next_departure %}
        {% if s.state in ['unknown', 'unavailable'] %}
          No more trains today.
        {% else %}
          Train {{ s.attributes.train_id }} at
          {{ (s.state | as_datetime | as_local).strftime('%-I:%M') }}
          {%- if s.attributes.status_text %}, {{ s.attributes.status_text }}{% endif %}.
        {% endif %}
```

## Dashboard notes

For a phone dashboard that is ready to use, see
[The Trains dashboard](#the-trains-dashboard). The rest of this section is
for people who make their own dashboard.

The departure sensors are timestamps. Home Assistant's standard entity rows
show them as relative time ("in 6 minutes"), and they update this on their own
clock.

If you make a table, calculate the minutes from the state. But note that the
table updates when an entity changes, not on a clock. So it updates at about
each poll interval, not each minute.

Show `status_text`. Do not make your own text from `status` and
`delay_minutes`; `status_text` does this for you.

## Reliability

The default endpoint is private and not documented, so the integration is
built to be careful:

- Each GraphQL request asks for a **fixed list** of fields, not for all
  fields. If a request asks for a field that the server cannot fill, the
  *whole* response is empty, not only that field.
- If the integration gets a status value that it does not know, it uses
  `unknown` and does not raise an error. The list of values is not documented,
  and we assume that it is not complete.
- Times are clock times as text, with no date and no time zone. The
  integration reads all times as `America/New_York`, and it has code for
  trips that go past midnight.
- The tests use **recorded real responses**, including a live disruption. If
  NJ Transit changes its data, a test fails. Your installation does not stop
  working without warning.

These steps make problems less likely, but they cannot prevent all of them.
If NJ Transit changes the endpoint, this integration will need an update. Or
you can change the commute to the [RailData source](#choosing-a-data-source),
which NJ Transit documents and supports.

## Troubleshooting

**All entities are `unavailable` after I changed the configuration.** When you
change options, the entry reloads. Wait a few seconds.

**A train shows that goes to a different place.** Check the trip planner
before you report a bug. A train marked "Hoboken" can get to Penn Station
through Newark Broad Street before the direct train. By default the
integration shows only direct trains, so this should not happen often.

**A departure has no status.** `status_raw` is empty and `delay_minutes` is
`null` until the board has live data. This is normal for trains more than
about an hour away.

**The calendar shows a cancelled train.** The calendar is the timetable. It
shows cancellations only for departures that are on the live board.

**RailData says that there are no more sign-ins today.** You can make ten
token requests a day, and the integration usually uses one. If you
reconfigure or restart many times, or if the stored token is broken, the
integration can use them all. Wait until midnight Eastern time.

**Other problems.** Download diagnostics from the integration's device page:
Settings → Devices & Services → NJ Transit → the device → ⋮ → **Download
diagnostics**. The diagnostics show the data source and never include
credentials.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). If you use an AI agent to work on this
project, [AGENTS.md](AGENTS.md) and [SPEC.md](SPEC.md) give information that
the code does not show, mainly the problems that the API can cause.

## Disclaimer

This project is not affiliated with, endorsed by, or supported by NJ Transit.
The train and schedule data belongs to NJ Transit. The NJ Transit logo is a
trademark of NJ Transit. This project uses it only to identify the service,
and this repository's license does not cover it.

[hacs]: https://github.com/hacs/integration
[hacs-shield]: https://img.shields.io/badge/HACS-Custom-41BDF5.svg
[marketplace-repo]: https://my.home-assistant.io/redirect/hacs_repository/?owner=dknowles2&repository=ha-njtransit&category=integration
[marketplace-shield]: https://my.home-assistant.io/badges/hacs_repository.svg
[config-flow]: https://my.home-assistant.io/redirect/config_flow_start/?domain=njtransit
[config-flow-shield]: https://my.home-assistant.io/badges/config_flow_start.svg
[build]: https://github.com/dknowles2/ha-njtransit/actions/workflows/build-and-test.yml
[build-shield]: https://github.com/dknowles2/ha-njtransit/actions/workflows/build-and-test.yml/badge.svg
[releases]: https://github.com/dknowles2/ha-njtransit/releases/latest
[import]: https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fdknowles2%2Fha-njtransit%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fnjtransit%2Fcommute_disruption.yaml
[workday]: https://www.home-assistant.io/integrations/workday/
[import-shield]: https://my.home-assistant.io/badges/blueprint_import.svg
[import-live]: https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fdknowles2%2Fha-njtransit%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fnjtransit%2Ffavorite_live_activity.yaml
[import-live-shield]: https://my.home-assistant.io/badges/blueprint_import.svg
[live-activities]: https://companion.home-assistant.io/docs/notifications/live-activities/
[visibility]: https://www.home-assistant.io/dashboards/sections/#show-or-hide-section-conditionally
[card-mod]: https://github.com/thomasloven/lovelace-card-mod
