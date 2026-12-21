"""Change the track circuits of the RailData feed into platform numbers.

``getVehicleData`` gives the last track circuit of each running train, not a
platform. A track circuit is a section of track that the signal system
monitors, with a name such as ``JO-AJO13ATK``. At a station where we know how
the circuits are named, the name tells which platform the train is at. It
tells this before the departure board does. At New York Penn, the board shows
the track about ten minutes before departure. The circuit usually shows the
train at its platform twenty minutes before departure (SPEC §2.9).

Each station has its own decoder, and it is a formula, not a table. At Penn,
the signal system numbers the platform tracks in the opposite direction from
the public signs, and the two numbers are the same at 11::

    platform = 22 - n

where ``n`` is the number after ``AJO`` in ``JO-AJO13ATK``, or the two
digits after ``-A`` in ``AA-A190TK``. We wrote this as a guess from five
pairs on the first night. The next ten pairs, which it had not seen,
confirmed it, and it was correct for 229 of 231 board postings over the next
days. Only circuits that end in ``TK`` are track circuits. The others
(``R``, ``P``, ``N``, ``UP``, ``DP`` ...) are route and switch indications,
where a train can wait at a signal. They decode to nothing, with one
exception: ``AA-145R``, which is where the feed shows a train at platform 1.

Stations that have no entry in :data:`DECODERS` decode to nothing. That is
the correct answer, not a wrong one. To add a station, record its feed and
its board together for a few days, and find the rule. This is what
``scripts/collect_raildata.py`` and ``scripts/occupancy.py`` did for Penn.
"""

from __future__ import annotations

import re
from collections.abc import Callable

# `JO-AJO13ATK`, `JO-AJO13BTK`, and `JO-AJO16TK` with no letter (one time in
# eight). We did not decode the form with no letter for the first week,
# because nobody had seen one. Of the 20 recorded before a board posting, 19
# agreed with the board. That is the same rate as the forms with a letter.
_PENN_AJO = re.compile(r"AJO(\d+)[AB]?TK$")
_PENN_A_SERIES = re.compile(r"-A(\d\d)\dTK$")

# Penn's platforms are 1 to 21. A value outside that range is a circuit that
# the formula does not describe. It is not an unknown platform.
_PENN_PLATFORMS = range(1, 22)

# Circuits that the formula does not cover, where the feed shows a train
# standing.
#
# `AA-145R` looks like a route indication, and the `TK` rule decoded it to
# nothing. But the feed shows a train that waits at platform 1 on it. A
# train that leaves from 1 is usually on it when the board shows the track,
# and the feed never shows such a train on `AA-A210TK`. That is why the
# decoder missed four fifths of the trains at track 1, but only about one
# fifth at tracks 2 to 4. Over 72 weekdays from 2026-09-10, 1,079 of the
# 1,094 departures that were on it when the board first showed a track left
# from 1. The feed never showed an eastbound train on it (#130 has the
# numbers).
_PENN_EXCEPTIONS = {"AA-145R": "1"}


def _penn(circuit: str) -> str | None:
    """Return the platform for a New York Penn circuit."""
    if circuit in _PENN_EXCEPTIONS:
        return _PENN_EXCEPTIONS[circuit]
    found = _PENN_AJO.search(circuit) or _PENN_A_SERIES.search(circuit)
    if not found:
        return None
    platform = 22 - int(found.group(1))
    return str(platform) if platform in _PENN_PLATFORMS else None


DECODERS: dict[str, Callable[[str], str | None]] = {
    "NY": _penn,
}
"""Circuit decoders, with the two-character station code as the key."""


def decode_platform(station_code: str, circuit: str | None) -> str | None:
    """Return the public platform for ``circuit`` at a station.

    :param station_code: The two-character code of the station, for example
        ``NY``.
    :param circuit: The ``ICS_TRACK_CKT`` value of the feed.
    :return: A platform number as the signs show it, or ``None`` when the
        station has no decoder or the circuit is not a platform track.
    """
    if not circuit:
        return None
    decoder = DECODERS.get(station_code.upper())
    if decoder is None:
        return None
    return decoder(circuit.strip().upper())


def has_decoder(station_code: str) -> bool:
    """Return whether there is a decoder for the platform circuits of a station."""
    return station_code.upper() in DECODERS
