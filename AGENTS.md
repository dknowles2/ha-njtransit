# Agent instructions for ha-njtransit

`ha-njtransit` is a HACS custom component for Home Assistant. It shows NJ
Transit rail departures and service alerts for one commute.

- **[SPEC.md](SPEC.md) is the source of truth.** Read it before you write code.
  It describes the API, the limits that we found by testing, and the reason
  for each design decision. Some of those decisions look wrong until you know
  what we tried before.
- [CONTRIBUTING.md](CONTRIBUTING.md) tells you how to fork the repository and
  send a pull request.

## Know this first

There are two data sources. Each commute reads from one of them (SPEC §2.9).

The default source is the private GraphQL endpoint that njtransit.com uses. It
has no authentication and no documentation, and NJ Transit does not promise to
keep it the same. Introspection is off, and a web application firewall (WAF)
is in front of it. We found all that we know about it by examining the
website. It can change at any time.

The other source is NJ Transit's documented RailData API. It needs a developer
account and limits the number of calls: ten sign-ins a day and five schedule
downloads a day. `api/raildata.py` keeps the token and each station-day that
it downloads in storage, so a restart uses no calls. If you change that file,
keep this behavior. Never log, print or assert on a credential.

RailData gives one thing that the website cannot: the signal system's data
about which platform a train is at. `api/circuits.py` decodes this data for
each station. At this time it decodes only New York Penn.
**`Departure.signaled_track` is separate from `Departure.track` on purpose.**
`scripts/signal_accuracy.py` measures the signal against the board. If you put
the signal value into the board value, the script would compare the signal
with itself.

The code above `api/` sees only the models. Both clients implement the
`RailSource` protocol in `api/source.py`. A coordinator or entity must not
depend on which client it has.

A RailData commute does not keep its own credentials. It refers to a separate
*account* config entry (`account.py`). The account entry signs in one time
and owns the shared client and the `CoordinatorStore`. Before you change the
RailData steps in `config_flow.py`, the split between account and commute
setup in `__init__.py`, or `async_migrate_entry`, read SPEC §2.9 and §8.1.
When a user adds a commute to an account that is already set up, the
integration must not sign in again. When NJ Transit rejects a credential, the
integration must ask for it one time, on the account, not one time for each
commute that uses it.

Because of what the website endpoint is, two rules apply to all of the code:

1. **Do not add fields to a GraphQL field selection without a good reason.**
   If you ask for a field that the server cannot fill, the *whole* response
   becomes null, not only that field. `getTrainStations { latitude }` returns
   `data: null`, because `Station.latitude` cannot be null in the schema but is
   null in the data. Each query in `api/queries.py` has a fixed selection that
   is the same as the one that njtransit.com sends. See SPEC §3.1.
2. **Always use named operations with `variables`.** The WAF rejects arguments
   written in the query text with `{"status":400,"message":"Malformed
   request"}`. This is not a GraphQL error, so the code needs a separate error
   path for it. See SPEC §3.2.

## Checking the real API

Introspection is off, so `scripts/extract_ops.py` finds the site's GraphQL
operations in its JavaScript bundles:

```sh
uv run python scripts/extract_ops.py               # list operations
uv run python scripts/extract_ops.py --diff ops.json  # non-zero exit on drift
```

It also reports root fields that the bundles use but that are in no operation
that it can read. These are queries stored in short, renamed constants, which
its regular expression cannot find. `getTrainScheduleStationsRailForDV` is one
of these, and the integration needs it. So do not assume that the list of
named operations is complete.

## Fixtures are evidence

We recorded `tests/fixtures/raildata/` on 2026-09-14 at 21:27 EDT from the
production RailData API. All calls were made in the same minute, so the New
York board and the vehicle feed show the same moment. The board showed train
3889 on track 3, and the vehicle feed showed it on track section
`AA-A190TK`, which decodes to track 3. This pair is the test that guards the
decoder. Most of `station_msg.json` comes from the examples in the API
documentation, because the live feed was empty at that time. The one real
message that came forty minutes later is at the end.

`tests/fixtures/` holds the responses to all queries, recorded in the same
minute during a live disruption on the Morris & Essex lines on 2026-08-03.
Because they come from the same minute, the tests can compare the two feeds
from start to end.

The fixtures exist to prove one fact: **each feed has problems that the other
does not show.** The alerts named trains `309, 6311, 6324, 6607`. At the same
time, the board showed `6320` and `6311` as cancelled. Train `6320` was
cancelled on the board and was not in the alert feed.

The integration exists to compare the two feeds. If it did not, a `rest:`
sensor would be enough. **If a change stops the disruption binary sensor from
turning on for `6320` with these fixtures, the change breaks the main purpose
of the integration.** Do not change the test to make it pass.

Do not record these fixtures again to make a test pass.

## Problems that this API causes

- **Get station names from `getTrainScheduleStationsRailForDV` and use them
  exactly.** The board and the trip planner both accept these names. Never make
  a name yourself. Most names end in `Station` or `Terminal`, but
  `MetLife Stadium` and `Penn Station New York` do not.
- **That list has extra names for some stations, so `title` is not a unique
  key.** 177 rows describe 167 stations. New York Penn is there three times.
  Remove duplicates by `pentaStationID`. That value is also the stable value
  for unique IDs. See SPEC §3.5.
- **For names that are not in that list, each station and each query acts
  differently.** The board accepts names that are almost correct. The planner
  does not, and it is not consistent: `Hoboken`, `Hoboken Station` and
  `Hoboken Terminal` all work, but `Short Hills` alone does not. Do not make a
  rule from one station that works.
- **A wrong station name looks the same as "no service".** Both give a general
  "unable to find trips" error. This is the worst problem in the API. If code
  hides this error, users get no message in exactly the case that they report.
- **Line names are a fourth set of names, and the board's set is not useful.**
  `lineAbbreviation` is `M&E`. This is not the same as `MNE` in the alert feed,
  or the value in `getTrainLines`. Match on the `line` *titles* on the board.
  These are the same as `getTrainLines` for twelve of thirteen lines; the
  exception is `Morristown Line`. If the code cannot find a line, it keeps the
  train. See SPEC §6.4.
- **The trip planner always gives exactly 3 trips for each call.** One query
  for Short Hills → NY Penn gives 4 trains. The real service day has 51. Code
  that needs all of the day's trains must request page after page (SPEC §2.6).
  The spec itself had this bug before we found it. The test that asserts
  `51 trains, not 4` prevents it.
- **The board shows only direct trains.** Trips with a change of train are
  real. Train `880` shows `Hoboken` but gets to Penn before the direct train
  that leaves 21 minutes later. But the board cannot tell you that you must
  change, or where. A row that shows a different destination from yours is
  worse than no row. Short Hills to Penn has 23 direct trains a day, and 18
  more that need a change. If no direct train runs, the integration keeps the
  trains that need a change. So a trip between two branches shows those trains
  and not an empty board. See SPEC §2.7.
- **A direct train is not `len(train_ids) == 1`.** That counts only rail legs.
  A train to Hoboken that continues on PATH would look like a direct train.
  Use `has_transfer`. It uses `transport_legs` and counts all parts of the trip.
- **The planner can send you by bus and subway.** `travelMode` is the only call
  parameter that is not the same as on njtransit.com. The site sends `BCTLXR`.
  Send `C`. The other modes give only trips that §2.7 removes. Each call gives
  only three trips, so each of those trips takes the place of a direct train.
  With `C`, the code makes 18 calls and not 24, and gets more of the trains it
  needs. See SPEC §2.5.
- **The arrival time of a trip is the time for the whole trip, not for the last
  rail leg.** They are different when the trip continues by a different mode.
  The time of the last rail leg is always too early: it showed a 1 hr 7 min
  trip as 42 minutes. Use `_terminal_time`, not `rail_legs[-1]`.
- **The stop list writes statuses differently from the board.** It writes
  `OnTime`; the board writes `on time`. It is the same field with the same
  meaning. We found this only because a test with a recorded fixture checked
  the parsed value. Its station names are also different: `Short Hills`, where
  the config flow stores `Short Hills Station`.
- **Train IDs are strings, not numbers.** Trenton's board includes Amtrak `A79`
  and SEPTA trains.
- **Status values do not use the same case.** `Cancelled` and `CANCELLED`
  both occur in one response for the same state. Compare without case, keep
  the original string, and use `UNKNOWN` for a value that you do not know. Do
  not raise an error. The list of values is not documented, and we assume that
  it is not complete.
- **Times are clock times as text**, with no date and no time zone. All times
  are `America/New_York`, and the code must handle trips that go past
  midnight.

## Brand images

`custom_components/njtransit/brand/` holds the icons that Home Assistant shows
for this integration. A script makes them; nobody draws them by hand:

```sh
uv run python scripts/generate_brand.py
```

The image is **NJ Transit's official logo**. The maintainer chose it to
identify the service. `scripts/njtransit_mark.svg` is an unchanged copy of the
one that njtransit.com serves. Do not draw it again or change its style. It is
NJ Transit's trademark, and this integration is not affiliated with NJ
Transit. Keep the disclaimer in the README that says both of these things.
There is no `logo.png`, so Home Assistant uses the icon.

## Releases

To make a release, publish a GitHub release. That is all. `release.yml` writes
the tag into `manifest.json`, puts `custom_components/njtransit/` into
`njtransit.zip`, and attaches the file to the release. HACS downloads that
file. `hacs.json` gives its name.

If an upload fails, the release stays published with no file. Then nobody can
install it, and nobody knows until someone tries. Do not delete the release
and make it again. Run the workflow again manually for the same tag:

```sh
gh workflow run release.yml -f tag=2026.8.0
```

You can run the upload more than one time with no problem. The last step fails
with an error if the file is not attached after the upload.

**Do not put a real version in `manifest.json`.** It has the `0000.0.0`
placeholder on purpose. The release workflow does not run if the placeholder is
not there, so an old version that someone typed by hand can never be released.
`tests/test_packaging.py` checks this and the other packaging rules. So these
problems fail in the pull request, not after a tag exists.

On each merge, release-drafter lists the merged pull requests, and then Claude
rewrites the list as notes for users. The list stays in the draft, under "Full
changelog". A merge replaces changes that you make to the draft by hand, so
edit it just before you publish. If Claude fails, the draft keeps its old
notes, or gets the plain list if it had none, and the daily run tries again.
Dependabot merges start no run, so the daily run also adds those.

Claude signs in with the `CLAUDE_CODE_OAUTH_TOKEN` secret, which uses the
maintainer's Claude subscription. Make a new one with `claude setup-token`. Do
not use an API key. Claude reads pull request descriptions, which anyone can
write, so its job has a read-only token and no Bash. A separate job saves the
draft. Do not put the two jobs together.

release-drafter adds labels from the Conventional Commits prefix in the pull
request title: `feat:` goes under new features, and `fix:` goes under bug
fixes. This is another reason to use the correct prefix.

**Labels change only the section of the changelog, never the version.** Each
release increases the patch number. In a semver project, `enhancement` would
increase the minor number. But in CalVer the minor number is the month. So a
`feat:` merged in August would give `2026.9.0`: a September release, in August.
For this reason, `.github/release-drafter.yml` does not map labels to major or
minor versions. Do not add that mapping again to fix a problem.

The autolabeler runs as a **separate job** on `pull_request`. When it was part
of the same workflow, it never added a label and gave no error. On a pull
request, the main action gets `refs/pull/N/merge`, which is a temporary merge
commit. So the action always runs in dry-run mode, and dry-run mode writes no
labels and no releases. If merged pull requests have no labels again, look for
`forcing dry-run mode` in the Release Drafter log. Do not look at the
configuration first.

**Tags are CalVer with no prefix: `2026.8.0`, not `v2026.8.0`.** ha-pitboss,
pyschlage and Home Assistant use the same format.

The workflow sets the version number of the draft. release-drafter can only
increase one number of the last tag, so in November it gave `2026.9.4`. So the
workflow runs `scripts/next_calver.py`, which gives `.0` for this month or the
next patch number. It gives that value to the action as the `version` input.
A daily scheduled run sets a new number on a draft when the month changes, also
if nothing was merged. The month is the month in New York. If a draft gives a
version that is not this year and month, look at the log of that run. Do not
change the tag by hand. The step fails with an error if it cannot read the
latest release.

The release workflow removes a `v` at the start of a tag before it writes the
manifest. So a tag with a `v` still gives a correct version. This is
protection against a mistake. It does not mean that you can change the format.

## Layering

`custom_components/njtransit/api/` must not import `homeassistant`. It uses an
`aiohttp.ClientSession` that the caller gives it, and it raises its own
exceptions.

The client is part of this repository and is not published to PyPI. **This
integration is not for Home Assistant Core.** So the Core rule that would put
`api/` in a separate PyPI package does not apply.

We keep the separation and the test that checks it anyway, because they are
useful:

- You can test the API code without a Home Assistant fixture.
- A standalone script can check the problems listed in this file against the
  live endpoint.

If the test fails, do not add an exception.

**This integration is not for Core, but the quality must be the same as for
Core.** Do what Core requires: full type annotations, a config flow with no
YAML, unique IDs on all entities, no I/O in properties, translated strings,
diagnostics, and tests that would pass a Core review. We do not submit to Core
because the endpoint is private and not documented. That is not a reason for
lower quality.

## Before committing

Run the same checks that CI runs, and make sure that all of them pass:

```sh
uv run coverage run -m pytest
uv run coverage report      # enforces fail_under = 97
uv run ruff check .
uv run ruff format --check .
uv run mypy .
```

It is easy to forget `ruff format --check`, because `ruff check` passes
without it. CI runs both in the same step. If you do not run it, the pull
request fails because of a line-length change, and all other checks pass.

`./scripts/mutation_check.sh` breaks one real behavior at a time and checks
that the tests find the problem. It is not part of CI, and you do not run it
for each change. Run it after you change the behavior in `event.py`,
`coordinator.py`, `binary_sensor.py`, `api/circuits.py`, the Live Activity
blueprint, or the card. vitest checks the card changes, not pytest. The script
uses `run_card` for them. If you run the wrong test suite on a broken card, it
passes, and it looks like a missing Python test.

Each problem that this script has found was a line that tests ran, but under a
test that could not fail. For example, `pick_favorite` never matched a
favorite train, and the test for the direct-only trip filter checked only that
"some trains resolved". A SKIP means that a pattern no longer matches the
code, and the entry must be written again.

**We test the blueprints too, and we must.**
`tests/test_blueprint_live_activity.py` and `tests/test_blueprint_disruption.py`
copy the real blueprint into the test configuration, make an automation from
it, and run it. They check what the automation sends to a mock notify service.
None of the Python tests found any of the blueprint bugs in this repository.
All of them were visible on a phone: a countdown to a cancelled train, a
notification on a day off, and `as_timestamp` raising an error on `unknown`.
The integration does not own that logic, so tests of the integration could not
find these bugs.

These tests need two things:

- Set an `expected_lingering_timers` fixture. The Live Activity blueprint's
  five-minute refresh is a real timer, not a leak.
- Remove `clear_notification` from the recorded calls before you assert that
  nothing was sent. It runs at each poll that has no change, so if you count
  it, you cannot assert "sent nothing".

**We test the analysis tool too.** `tests/test_analysis_models.py` tests the
models and, most importantly, `score()`. We moved `score()` out of
`evaluate()` so that a test can check the leave-one-day-out split. When this
code is wrong, it does not crash. It gives a number that looks like a real
result. An early version gave each model the day that it was scored on, and
`m2 by train+weekday` showed 100% top-1. On the printed table, that looks the
same as a correct result.

Make a leakage test like this: m4 uses its full ranking when the exclusion
removes all items from the list. So if the train has only one possible track
in the fixture, the test cannot tell a leak from correct behavior, because the
full ranking gives the correct answer in both cases. Give the train two
possible tracks.

**We test the example dashboard too.** You cannot load and run a Lovelace
dashboard in a test. So `tests/test_dashboard.py` takes each card from the
YAML and renders it with Home Assistant's template engine, against states that
the test sets. These cards only render data, and all of their bugs were
rendering bugs, so this is enough.

The tests find cards by text in their content, not by position. So if
someone changes the order of the dashboard, a test cannot test a different
card without an error. One test asserts that the two commutes are the same
except for the prefix, because nothing else makes sure that a fix goes into
both. Another test asserts that the dashboard's overdue threshold is the same
as `TRACK_OVERDUE_LEAD`. Nothing else connects these two numbers, and the
constant has moved one time already.

**The Lovelace card uses a second set of tools.** `frontend/` holds TypeScript
and Lit. `custom_components/njtransit/frontend/njtransit-card.js` is the built
bundle. It is **committed**, because HACS copies files and runs no build.

```sh
cd frontend
npm ci
npm run typecheck
npm test          # vitest, jsdom
npm run build     # rewrites the committed bundle
```

If you change the card but do not build it, the old card is released, and no
Python test fails. So CI builds the card again and fails if the result is
different. Run `npm run build` and commit the result in the same change as the
source.

`frontend.py` serves the card. The card is not a separate HACS plugin
repository. HACS installs one category for each repository, so a plugin would
be a second thing to install and update. Its version could also be different
from the entity attributes that it reads, with no warning. Because of this, the
manifest declares `frontend` and `http`, and `requirements.txt` pins
`home-assistant-frontend`. `pytest-homeassistant` does not include that
package. Without it, each test that sets up an entry fails with
`No module named 'hass_frontend'`.

`TRACK_OVERDUE_MINUTES` in `frontend/src/pills.ts` must be the same as the
integration's `TRACK_OVERDUE_LEAD`. `tests/test_frontend.py` reads the
TypeScript source and fails if they are different.

**vitest cannot see the styles, so check them in a browser.** jsdom does not
calculate `color-mix`, so no test can find a label that is difficult to read.
Show the card with states that you make by hand in a real page:

- Serve the built bundle.
- Replace `ha-card` with an element that has `display: block` and a
  background. (Page CSS cannot change the inside of the card's shadow root.)
- Put a light wrapper and a dark wrapper next to each other.

This is the only way that we found the two bugs that the card has had: a
cancelled train that showed "not posted yet" for its track, and an amber label
with a contrast of 3.33:1.

You can measure the contrast from the page, and you should measure it. Do not
only look at it. After the stylesheet mixes colors in oklab, the computed
styles are `oklab(...)` values. A simple `rgb()` parser then gives the same
number for all elements with no error, and that looks like "all correct".
Convert oklab to linear sRGB, put the transparent color on top of the card
background, and calculate the ratio from that. The `--ink` percentages in the
stylesheet come from these calculations. Nobody chose them by preference.

**Never write `\d` in a Jinja regular expression.** Jinja decodes string
literals with `unicode-escape`, so `'(\d+)'` raises "invalid escape sequence
... will not work in the future". The disruption blueprint had this problem for
weeks. On a future Python version, its lateness check would stop matching with
no error, and it would announce the delay at each poll again. Use `[0-9]`,
which needs no escape. The test suite makes deprecation warnings into errors,
which is how this problem became visible. `tests/conftest.py` sets this. If
you use `-W error::DeprecationWarning` instead, pytest does not start, because
Home Assistant raises deprecation warnings when you import it.

You can use `uv run pytest` alone when you work quickly. But run the coverage
command before you finish. CI enforces the coverage limit, so new code without
tests fails there and not on your computer.

Run `mypy .`, not `mypy custom_components/njtransit`. CI checks the whole tree,
and otherwise it is easy to miss errors in `tests/`.

`tests/test_snapshots.py` records the state and attributes of all entities
with the recorded data. This test finds an entity that disappears or an
attribute that has a new name. Update it only when you intend to, never only to
make a build pass:

```sh
uv run pytest tests/test_snapshots.py --snapshot-update
```

A snapshot diff is a change in behavior. Read it before you accept it. If you
cannot explain a line of the diff, that line is the bug.

## Commit / PR conventions

- Commit subjects and pull request titles use Conventional Commits:
  `feat(api): ...`, `fix(sensor): ...`, `docs: ...`, `test: ...`, `ci: ...`.
- Keep each pull request small: one change for each pull request. Do not put
  fixes that are not related into one pull request, also when you make many
  changes.
- When a change does not agree with SPEC.md, update SPEC.md in the same pull
  request. A spec that does not agree with the code is worse than no spec.
