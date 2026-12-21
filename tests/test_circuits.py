"""Decoding track circuits into platforms."""

from __future__ import annotations

import pytest

from custom_components.njtransit.api.circuits import decode_platform, has_decoder


class TestPenn:
    """New York Penn: platform = 22 - n."""

    @pytest.mark.parametrize(
        ("circuit", "platform"),
        [
            # The AJO series, letter A or B, from both ends of the scale.
            ("JO-AJO13ATK", "9"),
            ("JO-AJO11BTK", "11"),
            ("JO-AJO21ATK", "1"),
            ("JO-AJO1ATK", "21"),
            # And without a letter: train 6643 on 2026-09-15, seen here at
            # 16:23 and posted on track 6 at 16:36.
            ("JO-AJO16TK", "6"),
            # The prefix is not part of the rule.
            ("AA-AAJO13ATK", "9"),
            # The A-series, two digits then one more.
            ("AA-A190TK", "3"),
            ("AA-A150TK", "7"),
            # Recorded with the board: train 3889 shown on track 3, and here.
            ("aa-a190tk", "3"),
            # The cars of a platform 1 train are reported on a route
            # indication, not on AA-A210TK: 1,079 of 1,094 departures that
            # were here when the board first showed a track left from 1
            # (#130).
            ("AA-145R", "1"),
            ("aa-145r", "1"),
        ],
    )
    def test_decodes_platform_circuits(self, circuit: str, platform: str) -> None:
        assert decode_platform("NY", circuit) == platform

    @pytest.mark.parametrize(
        "circuit",
        [
            # Route and switch indications where a train stops at a signal.
            "JO-AJO13AR",
            "JO-AJO13AP",
            "JO-AJO13AUP",
            "AA-A190DP",
            # The routes that a train from platform 1 goes across when it
            # leaves. It is no longer on the platform, so these must not
            # decode to 1.
            "AA-143R",
            "AA-139R",
            "AA-125R",
            "AA-125DN",
            # Track circuits that are not platforms: the switches outside the
            # station and the track after them.
            "AA-A2TK",
            "AA-062TK",
            "AA-1552TK",
            "JO-AJO0ATK",
            "JO-AJO22TK",
            "HO-7022TK",
            "",
        ],
    )
    def test_everything_else_decodes_to_nothing(self, circuit: str) -> None:
        assert decode_platform("NY", circuit) is None

    def test_none_is_tolerated(self) -> None:
        assert decode_platform("NY", None) is None


class TestOtherStations:
    """A station with no decoder gives no answer, never a wrong answer."""

    def test_unknown_station_decodes_nothing(self) -> None:
        assert decode_platform("RT", "AA-A190TK") is None
        assert not has_decoder("RT")

    def test_station_code_is_case_insensitive(self) -> None:
        assert has_decoder("ny")
        assert decode_platform("ny", "AA-A190TK") == "3"
