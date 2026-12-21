#!/usr/bin/env python3
"""Record the position of each NJ Transit train, next to the Penn board.

NJ Transit's RailData API (which needs a sign-in) gives, for each running
train, the last *track circuit* that found it. A track circuit is the part of
the signal system that detects a train on a section of track. So this is a
physical fact about where the train is. At New York Penn, the circuits have
the prefix of A interlocking, which is the group of switches that leads to the
platforms. If those circuit names decode to platform numbers, this gives what
all the models in this repository do not have: the platform before
DepartureVision shows it.

At first, nobody knew how to decode them. This script collects the data to
find out: the circuit of each train, each minute, next to the track that the
public board shows later. So the mapping comes from counts, and not from a
guess based on one train whose circuit had "11" in it.

Two feeds, one log:

* the RailData `getVehicleData` call, which lists only *running* trains. A
  departure that is not active yet is not in it, and its cars are in the feed
  under the number of the inbound train. This tells which inbound train
  becomes which departure: the cars arrive on a circuit as one train and
  leave as another.
* the public departure board for Penn, which shows the answer about nine
  minutes before departure.

The file is a change log. The script writes a line for a train only when its
circuit, next stop or board state changes, plus one heartbeat line for each
poll. This is the same format as `collect_nypenn.py`, for the same reasons,
and the same kind of replay can read it.

**Credentials.** The API gives a token that is valid for 24 hours, in exchange
for a username and a password, and permits ten exchanges a day. The script
reads both from a `key = value` file (`~/.njtransit` by default). Only the
owner must be able to read that file. The script never writes them to the
log, the journal or stdout. It stores the token next to the log, readable
only by the owner, and gets a new one when it is older than 23 hours, never
more often.

Usage:
    python scripts/collect_raildata.py --out raildata.jsonl

Runs until you stop it. You can start it again on the same file.

It uses only the standard library. This is a research tool, and it is not
part of the integration.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from types import FrameType
from typing import Any

RAILDATA = "https://raildata.njtransit.com/api/TrainData"
BOARD = "https://www.njtransit.com/api/graphql/graphql"
STATION = "New York Penn Station"

INTERVAL = 60
TIMEOUT = 20
USER_AGENT = "ha-njtransit-research/1.0 (+https://github.com/dknowles2/ha-njtransit)"

# The spec says 24 hours in production. The script gets a new token a little
# early, so a poll never uses an expired one. Ten exchanges a day are
# permitted. This uses one. The daily count resets at midnight, so a restart
# cannot go past the limit in one day.
TOKEN_LIFETIME = 23 * 3600

# The fields that must change before the script writes a line for a train.
# The file exists to record position changes, so the circuit is here. The
# board columns are here because the script pairs the circuit with the time
# the board shows the track.
WATCHED = ("circuit", "next_stop", "board_track", "board_status")

BOARD_QUERY = (
    f'query {{ getTrainDepartureScreens(station: "{STATION}") '
    "{ items { trainID departureDate track status line } } }"
)


def read_credentials(path: Path) -> tuple[str, str]:
    """Return (username, password) from a `key = value` file. Never print them."""
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep:
            values[key.strip().lower()] = value.strip()
    try:
        return values["username"], values["password"]
    except KeyError as missing:
        raise SystemExit(f"{path}: no {missing.args[0]} line") from None


def _post(
    url: str,
    form: dict[str, str] | None = None,
    body: bytes | None = None,
    content_type: str | None = None,
) -> Any:
    """Send a POST and decode the JSON. Use the User-Agent that identifies us."""
    headers = {"User-Agent": USER_AGENT}
    if form is not None:
        body = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif content_type:
        headers["Content-Type"] = content_type
    request = urllib.request.Request(url, data=body, headers=headers)
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return json.load(response)


def token_for(credentials: Path, cache: Path, clock: Any = time) -> str:
    """Return a valid token. Sign in again only when the stored token is old."""
    if cache.is_file():
        try:
            saved = json.loads(cache.read_text(encoding="utf-8"))
            if clock.time() - float(saved["at"]) < TOKEN_LIFETIME and saved.get(
                "token"
            ):
                return str(saved["token"])
        # The parentheses are necessary, and `fmt: skip` keeps them. The
        # formatter uses Python 3.14, which permits the form with no
        # parentheses. The computer that runs this has 3.13, which does not.
        # The script did not start because of this.
        except (ValueError, KeyError):  # fmt: skip
            pass
    username, password = read_credentials(credentials)
    reply = _post(
        f"{RAILDATA}/getToken", form={"username": username, "password": password}
    )
    token = reply.get("UserToken")
    if not token:
        raise SystemExit("getToken returned no token; check the credentials file")
    old = os.umask(0o077)
    try:
        cache.write_text(
            json.dumps({"at": clock.time(), "token": token}), encoding="utf-8"
        )
    finally:
        os.umask(old)
    return str(token)


def vehicles(token: str) -> list[dict[str, Any]]:
    """Return all running trains."""
    reply = _post(f"{RAILDATA}/getVehicleData", form={"token": token})
    if isinstance(reply, dict):
        if "errorMessage" in reply:
            raise ValueError(reply["errorMessage"])
        reply = reply.get("TRAINS", [])
    if not isinstance(reply, list):
        raise TypeError(f"expected a list of trains, got {type(reply).__name__}")
    return reply


def board() -> dict[str, dict[str, Any]]:
    """Return the public Penn board, as a dict from train number to row."""
    reply = _post(
        BOARD,
        body=json.dumps({"query": BOARD_QUERY}).encode(),
        content_type="application/json",
    )
    items = reply["data"]["getTrainDepartureScreens"]["items"]
    return {str(item["trainID"]): item for item in items}


def collect(
    out: Path, credentials: Path, interval: int, once: bool = False, clock: Any = time
) -> None:
    """Poll until stopped, and add each change to `out`."""
    cache = out.with_suffix(".token")
    seen: dict[str, dict[str, Any]] = {}
    running = True

    def stop(signum: int, frame: FrameType | None) -> None:
        nonlocal running
        running = False

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    with out.open("a", encoding="utf-8") as file:

        def write(record: dict[str, Any]) -> None:
            file.write(json.dumps(record, separators=(",", ":")) + "\n")
            file.flush()

        while running:
            started = clock.time()
            try:
                token = token_for(credentials, cache, clock)
                trains = vehicles(token)
                posted = board()
            except (
                urllib.error.URLError,
                TypeError,
                ValueError,
                TimeoutError,
                KeyError,
            ) as error:
                # This error never stops the script, and never shows the
                # credentials: urllib's error text has the URL, not the form
                # body.
                write({"type": "error", "t": int(started), "error": str(error)[:200]})
                print(f"poll failed: {str(error)[:200]}", file=sys.stderr)
            else:
                changes = 0
                on_board = set(posted)
                for train in trains:
                    train_id = str(train.get("ID"))
                    row = posted.get(train_id, {})
                    current = {
                        "circuit": train.get("ICS_TRACK_CKT") or None,
                        "next_stop": train.get("NEXT_STOP") or None,
                        "board_track": row.get("track") or None,
                        "board_status": row.get("status") or None,
                    }
                    if seen.get(train_id) == current:
                        continue
                    seen[train_id] = current
                    changes += 1
                    write(
                        {
                            "type": "change",
                            "t": int(started),
                            "train_id": train_id,
                            "line": train.get("TRAIN_LINE"),
                            "direction": train.get("DIRECTION"),
                            "sec_late": train.get("SEC_LATE"),
                            "sched_dep": train.get("SCHED_DEP_TIME"),
                            "board_dep": row.get("departureDate"),
                            "lat": train.get("LATITUDE"),
                            "lon": train.get("LONGITUDE"),
                            **current,
                        }
                    )
                # Trains on the board that are not running yet. Their track is
                # one half of a pair. The other half (the circuit) comes later
                # under the same number, or came earlier under a different one.
                for train_id in on_board - {str(t.get("ID")) for t in trains}:
                    row = posted[train_id]
                    current = {
                        "circuit": None,
                        "next_stop": None,
                        "board_track": row.get("track") or None,
                        "board_status": row.get("status") or None,
                    }
                    if seen.get(train_id) == current:
                        continue
                    seen[train_id] = current
                    changes += 1
                    write(
                        {
                            "type": "change",
                            "t": int(started),
                            "train_id": train_id,
                            "line": row.get("line"),
                            "direction": None,
                            "sec_late": None,
                            "sched_dep": None,
                            "board_dep": row.get("departureDate"),
                            "lat": None,
                            "lon": None,
                            **current,
                        }
                    )
                write(
                    {
                        "type": "poll",
                        "t": int(started),
                        "running": len(trains),
                        "on_board": len(posted),
                        "changes": changes,
                    }
                )

            if once:
                return
            remaining = interval - (clock.time() - started)
            while running and remaining > 0:
                clock.sleep(min(1, remaining))
                remaining = interval - (clock.time() - started)


def main() -> int:
    """Run the collector."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("raildata.jsonl"))
    parser.add_argument("--credentials", type=Path, default=Path.home() / ".njtransit")
    parser.add_argument("--interval", type=int, default=INTERVAL)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()

    if args.interval < 10:
        # The feed updates each train every 10-15 seconds (we measured a
        # median LAST_MODIFIED age of 8-14 s in six requests). So at ten
        # seconds, more polls give no more data. It is also 8,640 calls a day,
        # and the documented limit is 40,000. A faster poll gives no more
        # data. It only makes NJ Transit more likely to see us.
        print("refusing to poll faster than every 10 seconds", file=sys.stderr)
        return 2
    if not args.credentials.is_file():
        print(f"{args.credentials}: not found", file=sys.stderr)
        return 2
    if args.credentials.stat().st_mode & 0o077:
        print(
            f"{args.credentials}: readable by others; chmod 600 it first",
            file=sys.stderr,
        )
        return 2

    print(f"polling every {args.interval}s into {args.out}", file=sys.stderr)
    collect(args.out, args.credentials, args.interval, once=args.once)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
