#!/bin/zsh
#
# Break one real behavior at a time, and check that the tests find it.
#
# Coverage tells you that a line ran. It does not tell you that a test checked
# what the line did. Each problem that this script found was a line with 100%
# coverage, under a test that could not fail. Run it after you change
# behavior, not on a schedule.
#
#   ./scripts/mutation_check.sh
#
# SURVIVED means that the tests pass when that behavior is broken. SKIP means
# that the pattern is no longer in the file. Then you must write the entry
# again or remove it. The script reports it, and does not pass it with no
# message.
#
# The script restores the source files after each run, also after a failure.
# But always check `git status` after: if you stop a run, a mutation stays in
# the file.

set -u
cd "$(dirname "$0")/.." || exit 1

failures=0

# Break one thing, run one test suite, and restore the file.
#
# `suite` is the command that must now fail. The card is TypeScript and has
# its own test runner, so vitest must check a mutation in the card. pytest on a
# broken card would pass, and it would look like a missing Python test.
mutate() {
  local desc=$1 file=$2 from=$3 to=$4 suite=$5
  cp "$file" /tmp/njt_mutation_backup
  .venv/bin/python - "$file" "$from" "$to" <<'PY'
import sys, pathlib
path = pathlib.Path(sys.argv[1])
source = path.read_text()
if sys.argv[2] not in source:
    sys.exit(3)
path.write_text(source.replace(sys.argv[2], sys.argv[3], 1))
PY
  if [ $? -ne 0 ]; then
    echo "  SKIP     $desc (pattern no longer present)"
    cp /tmp/njt_mutation_backup "$file"
    failures=$((failures + 1))
    return
  fi

  # Use the exit code, not the output text. `-x` changes the line where the
  # summary is, and a grep for "failed" does not find the "FAILED" that `-x`
  # prints.
  eval "$suite" >/dev/null 2>&1
  local code=$?
  cp /tmp/njt_mutation_backup "$file"

  if [ $code -ne 0 ]; then
    echo "  caught   $desc"
  else
    echo "  SURVIVED $desc"
    failures=$((failures + 1))
  fi
}

run() {
  mutate "$1" "$2" "$3" "$4" "uv run pytest -q -x"
}

# The card is not built again here. vitest reads `frontend/src` directly, so
# the committed bundle has no effect on whether the tests find a mutation.
run_card() {
  mutate "$1" "$2" "$3" "$4" "npm --prefix frontend test"
}

# Puts back the order from release 2026.8.11. That order broke the second
# commute for all users who had two.
run "the card is claimed after an await instead of before" \
  custom_components/njtransit/frontend.py \
  "    hass.data[_REGISTERED] = True

    # This check is after the flag, on purpose. If the bundle is missing, the
    # flag stays set, so the next entries stop here. They do not check again
    # for a file that cannot appear while Home Assistant runs.
    path = bundle_path()
    if not await hass.async_add_executor_job(path.is_file):
        return" \
  "    path = bundle_path()
    if not await hass.async_add_executor_job(path.is_file):
        return

    hass.data[_REGISTERED] = True"

run "delay threshold >= becomes >" \
  custom_components/njtransit/binary_sensor.py \
  "delay >= self._threshold" "delay > self._threshold"

run "track_overdue fires for cancelled trains" \
  custom_components/njtransit/event.py \
  "and not cancelled" "and True"

run "track_overdue window 6min -> 60min" \
  custom_components/njtransit/event.py \
  "TRACK_OVERDUE_LEAD = timedelta(minutes=6)" \
  "TRACK_OVERDUE_LEAD = timedelta(minutes=60)"

run "knock-on window 30min -> 300min" \
  custom_components/njtransit/event.py \
  "KNOCK_ON_LEAD = timedelta(minutes=30)" \
  "KNOCK_ON_LEAD = timedelta(minutes=300)"

run "a shared board is bound to the entry that built it" \
  custom_components/njtransit/coordinator.py \
  '        super().__init__(hass, client, f"departures {station}", interval, shared=True)' \
  '        super().__init__(hass, client, f"departures {station}", interval)'

run "the shared alert feed is bound to the entry that built it" \
  custom_components/njtransit/coordinator.py \
  "        super().__init__(hass, client, name, interval, shared=True)" \
  "        super().__init__(hass, client, name, interval)"

run "a rejected credential on a shared coordinator tells nobody" \
  custom_components/njtransit/coordinator.py \
  "        if self.auth_failed is not None:
            self.auth_failed()" \
  "        if False:
            self.auth_failed()"

run "a reconfigured entry releases the wrong store" \
  custom_components/njtransit/__init__.py \
  "    key = entry.runtime_data.store_key
    store = store_for(hass, key)
    if store is None:
        return True

    await store.release_board(entry.runtime_data.origin, entry.entry_id)" \
  "    key = store_key(hass, entry)
    store = store_for(hass, key)
    if store is None:
        return True

    await store.release_board(entry.runtime_data.origin, entry.entry_id)"

run "direct-only filter disabled" \
  custom_components/njtransit/coordinator.py \
  "if not trip.has_transfer" "if True"

# The RailData account entry. A commute no longer has its own credentials. It
# refers to an account entry that owns the shared client. Reauth, migration
# and the order of setup all need that reference to be correct.
# The migration's check (`_async_ensure_account_entry` in `__init__.py`) is
# no longer the only thing that stops two commutes with one username from
# making two account entries. `async_create_account_entry` makes the account
# through the config flow's `async_step_import`, which sets the unique ID and
# aborts on a duplicate before it makes anything. So a second caller gets the
# existing account, also when the check is disabled. If you break only the
# check, you do not get two accounts. To test the rule of one account, you
# must break the fallback that reads the result of an aborted flow.
run "a raced account creation raises instead of returning the existing one" \
  custom_components/njtransit/account.py \
  "    existing = find_account_entry(hass, username)
    if existing is not None:
        return existing" \
  "    existing = find_account_entry(hass, username)
    if False:
        return existing"

run "a commute sets up before its RailData account is loaded" \
  custom_components/njtransit/__init__.py \
  "    if account_entry is None or account_entry.state is not ConfigEntryState.LOADED:" \
  "    if account_entry is None:"

run "a rejected credential asks every commute instead of the account" \
  custom_components/njtransit/coordinator.py \
  "        @callback
        def start_reauth() -> None:
            entry_id = self.account_entry_id
            if entry_id is None:
                return
            entry = hass.config_entries.async_get_entry(entry_id)
            if entry is not None:
                entry.async_start_reauth(hass)" \
  "        @callback
        def start_reauth() -> None:
            for entry_id in self._users:
                entry = hass.config_entries.async_get_entry(entry_id)
                if entry is not None:
                    entry.async_start_reauth(hass)"

run "an account unload schedules reloads even while Home Assistant is stopping" \
  custom_components/njtransit/__init__.py \
  "    if hass.is_stopping:" \
  "    if False:"

# The RailData source. The daily limits, or a correct signal, need each of
# these behaviors. Each had full coverage before any test checked it.
run "a stored RailData token is never reused" \
  custom_components/njtransit/api/raildata.py \
  "if isinstance(value, str) and value and self._token_usable(issued):" \
  "if False:"

run "a stale RailData token is presented anyway" \
  custom_components/njtransit/api/raildata.py \
  "return issued is not None and now_local() - issued < TOKEN_LIFETIME" \
  "return issued is not None"

run "an invalid RailData token is not replaced" \
  custom_components/njtransit/api/raildata.py \
  'if _error_message(payload) and "invalid token" in _error_message(payload):' \
  "if False:"

run "a fetched station-day is fetched again" \
  custom_components/njtransit/api/raildata.py \
  "            if key not in schedules:" "            if True:"

run "the signal is matched on train number alone" \
  custom_components/njtransit/api/raildata_parsing.py \
  "        return self.train_id == train_id and (
            self.scheduled is None or self.scheduled == scheduled
        )" \
  "        return self.train_id == train_id"

run "the signaling feed is read at every station" \
  custom_components/njtransit/api/raildata.py \
  "if not has_decoder(code) or not board.departures:" \
  "if not board.departures:"

run "a sighting is forgotten the moment the train stops moving" \
  custom_components/njtransit/api/raildata.py \
  "        return self._platforms.get(key)" \
  "        return self._platforms.pop(key, None)"

run "a train seen off its platform keeps the platform" \
  custom_components/njtransit/api/raildata.py \
  "                if sighting.platform is None:
                    self._platforms.pop(key, None)" \
  "                if sighting.platform is None:
                    pass"

run "remembered platforms outlive the board" \
  custom_components/njtransit/api/raildata.py \
  "            if key[0] == code and key not in current:" \
  "            if False:"

run "the signal overrides the board" \
  custom_components/njtransit/api/models.py \
  '        if self.track:
            return "board"' \
  '        if False:
            return "board"'

# The weekly signal score also uses this file to decode. So a bug here shows
# on phones, and also in the number that tells how correct the phones are.
run "circuits: a Penn circuit with no half-suffix stops decoding" \
  custom_components/njtransit/api/circuits.py \
  '_PENN_AJO = re.compile(r"AJO(\d+)[AB]?TK$")' \
  '_PENN_AJO = re.compile(r"AJO(\d+)[AB]TK$")'

run "circuits: platform 1's route circuit stops decoding" \
  custom_components/njtransit/api/circuits.py \
  '_PENN_EXCEPTIONS = {"AA-145R": "1"}' \
  '_PENN_EXCEPTIONS: dict[str, str] = {}'

run "a circuit outside the platform range decodes to a platform" \
  custom_components/njtransit/api/circuits.py \
  "return str(platform) if platform in _PENN_PLATFORMS else None" \
  "return str(platform)"

run "the schedule join pairs a train with tomorrow's run" \
  custom_components/njtransit/api/raildata_parsing.py \
  "and call.departs < arrival.arrives <= call.departs + _LONGEST_JOURNEY" \
  "and call.departs < arrival.arrives"

run "a blank RailData status reads as on time" \
  custom_components/njtransit/api/raildata_parsing.py \
  "    if not status_raw:
        return None
    seconds = _seconds(sec_late)" \
  "    seconds = _seconds(sec_late)"

run "a new password is vouched for by the old token" \
  custom_components/njtransit/api/raildata.py \
  "        if not fresh:" "        if True:"

run "the route refreshes a day after setup rather than in the morning" \
  custom_components/njtransit/coordinator.py \
  "        self.update_interval = until_next(ROUTE_REFRESH_AT, now)" \
  "        pass"

run "the Live Activity ignores the signaled track" \
  blueprints/automation/njtransit/favorite_live_activity.yaml \
  "        (signaled_track ~ ' (likely)' if signaled_track else none)) }}" \
  "        none) }}"

run "the Live Activity shows the signaled track as posted" \
  blueprints/automation/njtransit/favorite_live_activity.yaml \
  "        (signaled_track ~ ' (likely)' if signaled_track else none)) }}" \
  "        (signaled_track if signaled_track else none)) }}"

run "a signaled track appearing is not news to the Live Activity" \
  blueprints/automation/njtransit/favorite_live_activity.yaml \
  "           trigger.from_state.attributes.get('signaled_track')," \
  "           state_attr(source, 'signaled_track'),"

run "a rejected credential retries instead of asking for reauth" \
  custom_components/njtransit/coordinator.py \
  "            return await self.client.departures(self.station)
        except NJTransitAuthError as err:
            raise self._reject_credentials(err) from err" \
  "            return await self.client.departures(self.station)"

run "the retired track history is left in storage" \
  custom_components/njtransit/__init__.py \
  "    await _async_remove_retired_history(hass)
    if is_account_entry(entry):" \
  "    if is_account_entry(entry):"

run "favourite matching becomes case-sensitive" \
  custom_components/njtransit/__init__.py \
  "departure.train_id.upper() in favorites" \
  "departure.train_id in favorites"

run "alert train ids keep the prose's casing" \
  custom_components/njtransit/api/parsing.py \
  "found.upper() for found in _TRAIN_RE.findall(head)" \
  "found for found in _TRAIN_RE.findall(head)"

run "alert matching stops normalizing the board id" \
  custom_components/njtransit/binary_sensor.py \
  "if departure.train_id.upper() in alert.train_ids:" \
  "if departure.train_id in alert.train_ids:"

# The blueprint is not Python, but the bugs that users saw came from it, and
# `run` only changes text. Each of these is a real bug that got to a phone.

run "blueprint: as_timestamp loses its default" \
  blueprints/automation/njtransit/favorite_live_activity.yaml \
  "{%- set base = as_timestamp(scheduled, 0) -%}" \
  "{%- set base = as_timestamp(scheduled) -%}"

run "blueprint: fallback stops skipping cancelled trains" \
  blueprints/automation/njtransit/favorite_live_activity.yaml \
  "and state_attr(row, 'status') != 'cancelled' -%}" \
  "-%}"

run "blueprint: the arrival countdown ignores the window" \
  blueprints/automation/njtransit/favorite_live_activity.yaml \
  "       and not is_state(boarded, 'on')
       and in_window }}" \
  "       and not is_state(boarded, 'on') }}"

run "blueprint: standing at the station stops counting as near" \
  blueprints/automation/njtransit/favorite_live_activity.yaml \
  "{{ ns.near or at_origin | bool(false) or not ns.measured }}" \
  "{{ ns.near or not ns.measured }}"

run "blueprint: the origin radius swallows everywhere" \
  blueprints/automation/njtransit/favorite_live_activity.yaml \
  "{{ away is not none and away <= effective_radius | float(0) }}
    {%- endif -%}
  # True if you are at a place from which you can still catch this train." \
  "{{ true }}
    {%- endif -%}
  # True if you are at a place from which you can still catch this train."

run "blueprint: the commute window stops gating" \
  blueprints/automation/njtransit/favorite_live_activity.yaml \
  "and not is_state(boarded, 'on') and nearby | bool(false)
       and in_window }}" \
  "and not is_state(boarded, 'on') and nearby | bool(false) }}"

run "blueprint: turning a commute day off does not clear right away" \
  blueprints/automation/njtransit/favorite_live_activity.yaml \
  "  - trigger: state
    id: refresh
    entity_id: !input commute_day
    to:
      - \"on\"
      - \"off\"" \
  "  - trigger: state
    id: refresh
    entity_id: []
    to:
      - \"on\"
      - \"off\""

run "blueprint: an unset helper breaks config validation" \
  blueprints/automation/njtransit/favorite_live_activity.yaml \
  '              entity_id: "{{ boarded }}"
          - action: "{{ notify_action }}"' \
  '              entity_id: !input boarded_helper
          - action: "{{ notify_action }}"'

run "blueprint: the activity interrupts on every update again" \
  blueprints/automation/njtransit/favorite_live_activity.yaml \
  "                     'push': {'interruption-level': 'passive'},
                   } | combine({'chronometer'" \
  "                     'push': {'interruption-level': 'active'},
                   } | combine({'chronometer'"

run "blueprint: the board's own countdown pushes again" \
  blueprints/automation/njtransit/favorite_live_activity.yaml \
  "  changed: >-
    {{ riding" \
  "  changed: >-
    {{ true or riding"

run "disruption: bands compared for equality, not increase" \
  blueprints/automation/njtransit/commute_disruption.yaml \
  "{%- if (m[0] | int // 5) > was -%}" \
  "{%- if (m[0] | int // 5) != was -%}"

run "disruption: lateness diffed on raw text again" \
  blueprints/automation/njtransit/commute_disruption.yaml \
  "{%- set ns.bands = ns.bands + [m[0] | int // 5] -%}" \
  "{%- set ns.bands = ns.bands + [m[0] | int] -%}"

run "disruption: an unset window blocks everything" \
  blueprints/automation/njtransit/commute_disruption.yaml \
  "{{ windows | count == 0" \
  "{{ false"

# Release numbers. Both of these still give a version that looks correct. So
# they need a test. A look at the draft is not enough.

run "calver: a new month keeps counting the old month's patches" \
  scripts/next_calver.py \
  "    if (year, month) == (today.year, today.month):" \
  "    if True:"

run "calver: a release dated ahead is numbered backwards" \
  scripts/next_calver.py \
  "    if (year, month) > (today.year, today.month):" \
  "    if False:"

# The weekly report. When it fails, a section looks current but is old.

run "report: a frozen collection is reported as current" \
  scripts/weekly_report.py \
  "    elif run_at - max(newest) > STALE_AFTER:" \
  "    elif False:"

run "report: a half-written last line hides the newest record" \
  scripts/weekly_report.py \
  "        except ValueError:
            continue
        if isinstance(record, dict)" \
  "        except ValueError:
            return None
        if isinstance(record, dict)"

# The example dashboard. It is not part of the integration, but commuters
# read it, and you could see each of its bugs only on a screen.

run "dashboard: the hero falls back to a cancelled train" \
  dashboards/trains.yaml \
  "        {%- if states(row) not in nothing
               and state_attr(row, 'status') != 'cancelled' -%}" \
  "        {%- if states(row) not in nothing -%}"

run "dashboard: overdue claimed where no track is posted" \
  dashboards/trains.yaml \
  "        {%- elif not posting %}*\`Track not posted\`*" \
  "        {%- elif false %}*\`Track not posted\`*"

run "dashboard: the crowding hint fires when nothing differs" \
  dashboards/trains.yaml \
  "{%- if ns.best and ns.high > ns.low %}" \
  "{%- if ns.best %}"

run "status_text drops the delay" \
  custom_components/njtransit/api/models.py \
  'return f"{self.delay_minutes} min late"' 'return "late"'

# The Lovelace card. It can have the same bugs as the dashboard that it
# replaces, and two more that a markdown card could not have: a countdown that
# stops, and a timer that continues after the card is removed.

run_card "card: the hero falls back to a cancelled train" \
  frontend/src/commute.ts \
  'board.find((departure) => departure.status !== "cancelled")' \
  'board.find(() => true)'

run_card "card: overdue claimed where no track is posted" \
  frontend/src/commute.ts \
  'return board.some((departure) => departure.track !== null);' \
  'return true;'

run_card "card: the signaled platform is never shown" \
  frontend/src/pills.ts \
  '  if (departure.signaledTrack) {
    return { text: `Track ${departure.signaledTrack} (likely)`, tone: "accent" };
  }' \
  ''

run_card "card: the signal is shown as if the board had posted it" \
  frontend/src/pills.ts \
  '    return { text: `Track ${departure.signaledTrack} (likely)`, tone: "accent" };' \
  '    return { text: `Track ${departure.signaledTrack}`, tone: "accent" };'

run_card "card: the signal outranks the board" \
  frontend/src/pills.ts \
  '  if (departure.track) {
    return { text: `Track ${departure.track}`, tone: "accent" };
  }' \
  '  if (departure.signaledTrack) {
    return { text: `Track ${departure.signaledTrack} (likely)`, tone: "accent" };
  }
  if (departure.track) {
    return { text: `Track ${departure.track}`, tone: "accent" };
  }'

run_card "card: the crowding hint fires when nothing differs" \
  frontend/src/pills.ts \
  'return best !== null && high > low ? best : null;' \
  'return best;'

run_card "card: the tenth departure sorts as text" \
  frontend/src/commute.ts \
  '(a, b) => trailingIndex(a) - trailingIndex(b),' \
  '(a, b) => a.localeCompare(b),'

run_card "card: the countdown stops recomputing" \
  frontend/src/departures-card.ts \
  'this._timer = setInterval(() => {
      this._now = new Date();
    }, TICK_MS);' \
  'this._timer = undefined;'

run_card "card: an unposted track tints the whole card" \
  frontend/src/pills.ts \
  'let worst: Tone = "accent";' \
  'let worst: Tone = "muted";'

run_card "card: the tint stops following the pills" \
  frontend/src/pills.ts \
  'if (pill && SEVERITY[pill.tone] > SEVERITY[worst]) {' \
  'if (false) {'

run_card "card: the tick timer outlives the card" \
  frontend/src/departures-card.ts \
  'if (this._timer) {
      clearInterval(this._timer);' \
  'if (false) {
      clearInterval(this._timer);'

# The signal platform measurement. The second entry is the reason that the
# module exists: the version that we wrote by hand scored against the board's
# first track, and reported misses for departures where the signal was
# correct.
run "signal: healing is judged against the posting that got revised" \
  scripts/signal_accuracy.py \
  'healed = signal is not None and signal != board_final and board_final in after' \
  'healed = signal is not None and signal != board_first and board_first in after'

run "signal: the answer is graded against the posting that got revised" \
  scripts/signal_accuracy.py \
  'return self.signal is not None and self.signal == self.board_final' \
  'return self.signal is not None and self.signal == self.board_first'

run "signal: a sighting that arrives after the board counts as beating it" \
  scripts/signal_accuracy.py \
  'if at <= posted_at:' \
  'if at <= scheduled:'

run "signal: the first sighting is scored rather than the most recent" \
  scripts/signal_accuracy.py \
  'signal = before[-1][1] if before else None' \
  'signal = before[0][1] if before else None'

run "signal: the head start is credited with the board's indecision" \
  scripts/signal_accuracy.py \
  'return (self.board_first_at - self.signal_first_at).total_seconds() / 60' \
  'return (self.scheduled - self.signal_first_at).total_seconds() / 60'

run "signal: arrivals are scored against a departure board" \
  scripts/signal_accuracy.py \
  'and r.get("direction") == DEPARTING' \
  'and r.get("direction") != DEPARTING'

run "signal: a run is keyed by the feed's advancing scheduled time" \
  scripts/signal_accuracy.py \
  'if groups and at - datetime.fromtimestamp(groups[-1][-1]["t"], TZ) <= RUN_GAP:' \
  'if groups and groups[-1][-1].get("sched_dep") == record.get("sched_dep"):'

run "signal: healing is credited after the row has left the board" \
  scripts/signal_accuracy.py \
  'elif at <= left_board_at:' \
  'elif True:'

run "signal: the window is applied after the whole log is grouped" \
  scripts/signal_accuracy.py \
  'and datetime.fromtimestamp(when, TZ).date() < since' \
  'and False'

run "signal: the scorer stops decoding circuits" \
  scripts/signal_accuracy.py \
  '    return _decode_platform(STATION, circuit)' \
  '    return None'

echo
if [ $failures -eq 0 ]; then
  echo "all mutations caught"
else
  echo "$failures mutation(s) survived or went stale"
fi
exit $failures
