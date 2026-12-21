---
name: ha-njtransit-review
description: Reviews changes to the ha-njtransit Home Assistant integration. Use when reviewing a pull request, a branch, or uncommitted changes in this repository. Covers the undocumented NJ Transit GraphQL endpoint, the api/ layering boundary, and the fixture-based regression guards specific to this repo.
---

# Review ha-njtransit changes

This skill comes from the `ha-review` and `ha-integration-knowledge` skills of
Home Assistant Core (Apache-2.0). We changed it for a HACS custom component.
The quality-scale rules and the core file paths do not apply. The sections
about this repository are new.

## Scope

Review the changes on the branch and all uncommitted changes, compared with
the base:

```sh
git diff "$(git merge-base origin/main HEAD)"
```

For a pull request, first use `gh pr view` and `gh pr diff` to get context.

**Only review. Do not change the code that you review.** Report in the console
by default. Post to GitHub only when the user asks. Do not start subagents;
this repository is small enough to review directly.

Before you review a change in `api/`, read [SPEC.md](../../../SPEC.md). Some
decisions there look wrong until you know what was tried and measured.

## 1. GraphQL field selections — check these first

The schema of the endpoint does not agree with its data. Because of this, it
is dangerous to add fields to a selection. If a field cannot be null in the
schema but is null in the data, **the whole response becomes null**, not only
that field.

Report a change that:

- adds a field to a query in `api/queries.py` with no evidence that the server
  fills it. A field in the schema is not evidence: `Station.latitude` is in the
  schema and returns null.
- makes a query string by inserting values into it, and does not use a named
  operation with `variables`. The firewall rejects arguments written in the
  query with `{"status":400,"message":"Malformed request"}`, which is not a
  GraphQL error.
- adds a field selection that more than one query shares. The same type gives
  different filled fields when you reach it from different root fields.

## 2. Fixtures are evidence

`tests/fixtures/` holds responses recorded during a live disruption. All
queries were made in the same minute.

**Report all changes to a fixture.** There is only one correct reason for
one: a real change in the NJ Transit API. That change needs its own pull
request, a new recording of all queries in the same minute, and a note in
SPEC.md. If someone records a fixture again so that a test passes, the test
no longer tests anything.

Check that these are still true:

- The disruption binary sensor turns on for train `6320`. The board shows it as
  cancelled, and the alert feed does not mention it. This is the main reason
  the integration exists.
- The paging test for Short Hills → NY Penn still asserts **51 trains, not
  4**. This number prevents a bug that was once in the spec: the planner gives
  exactly 3 trips for each call, so one query gives almost no trains and shows
  no error.

## 3. Layering

`custom_components/njtransit/api/` must not import `homeassistant`. A test
checks this. If a change makes that test fail, move the Home Assistant code
out of `api/`. Never add an exception to the test.

Look for problems that the test cannot find:

- `api/` uses the shared aiohttp session of Home Assistant, and not the session
  that the caller gives it.
- `api/` raises `HomeAssistantError` or `UpdateFailed`, and not its own
  exceptions.
- `api/` imports a Home Assistant constant only to use its string value.

## 4. Parsing robustness

The values that this API sends are not documented, and we assume that the
lists are not complete. Report parsing code that:

- raises an error for a status, color or line code that it does not know. It
  must use `UNKNOWN` and keep the original value.
- compares status strings with case. `Cancelled` and `CANCELLED` both occur in
  one response.
- uses `trainID` as a number. Trenton's board includes Amtrak `A79`.
- does simple date calculations on the clock times. The data has no date and
  no time zone. All times are `America/New_York`, the code must handle trips
  that go past midnight, and daylight saving time needs `fold`.
- treats "no live data yet" as "zero delay". An empty `status` means "no live
  data yet", and the value must stay `None`.

## 5. Station names

The same station has three different names in different parts of the API. The
planner accepts different names for different stations: `Hoboken` works, but
`Short Hills` does not. Report code that expects one name to work in all
queries, or that makes a naming rule from one station that worked.

A wrong name and a real "no service" result give the same general error. If a
change hides that error, users get no message in exactly the case that they
report.

## 6. Home Assistant conventions

- Each entity has a `unique_id` that does not change. Commute entries use the
  origin/destination **pair** as their key, not only the origin.
- Coordinators in `hass.data` are shared, and the code counts their users.
  Check both directions. If two commutes share an origin and you unload one,
  the shared board coordinator must stay. When you unload the last one, the
  coordinator must stop.
- `unknown` and `unavailable` are used correctly. If no departures match at
  night, the state is `unknown`, because the integration works correctly.
- Blocking I/O does not run on the event loop. No `time.sleep`, and no
  synchronous `requests`.
- New strings that users see are in `strings.json` and in
  `translations/en.json`.

## 7. Things that can give false results

- Run `mypy .`, not `mypy custom_components/njtransit`. Otherwise it is easy to
  miss errors in `tests/`, and CI checks the whole tree.
- If a test suite passes on your computer but uses the network, it does not
  pass. Check that new tests use recorded fixtures and not live calls. A live
  test fails in CI, or it passes only sometimes, because it depends on the
  current NJ Transit service.
- If a change says "verified against the live API", check that the diff shows
  this. In the review, say exactly which parts were tested with fixtures and
  which parts were tested with the real endpoint.

## Posting a review

When the user asks you to post, use `gh pr review`. First say what is correct.
Then give the findings, most serious first. Show which findings block the
change and which are suggestions. Quote the line for each finding.
