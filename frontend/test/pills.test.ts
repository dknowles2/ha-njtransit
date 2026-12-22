/**
 * What the card shows about a platform, a delay and the crowding.
 *
 * In the YAML dashboard, the Markdown around the backticks set the *color* of
 * these. So the decision and how it looked were the same expression, and we
 * could test neither. Here, the decision gives a tone, and the stylesheet
 * uses it.
 */
import { describe, expect, it } from "vitest";

import {
  TRACK_OVERDUE_MINUTES,
  cardMood,
  crowdingPill,
  emptiestCars,
  statusPill,
  trackCell,
  trackPill,
} from "../src/pills.js";
import type { Pill } from "../src/pills.js";
import type { Departure } from "../src/types.js";

function train(overrides: Partial<Departure> = {}): Departure {
  return {
    entityId: "sensor.next_departure",
    scheduled: new Date("2026-08-09T22:31:00.000Z"),
    trainId: "6613",
    favorite: false,
    track: null,
    signaledTrack: null,
    status: "on_time",
    statusText: null,
    delayMinutes: null,
    crowding: null,
    cars: [],
    alerts: [],
    ...overrides,
  };
}

describe("the track pill", () => {
  it("says the track once there is one", () => {
    expect(trackPill(train({ track: "4" }), 20, true)).toEqual({
      text: "Track 4",
      tone: "accent",
    });
  });

  it("shows the signaled platform as likely before the board posts", () => {
    expect(trackPill(train({ signaledTrack: "7" }), 20, true)).toEqual({
      text: "Track 7 (likely)",
      tone: "accent",
    });
  });

  it("lets the board win over the signal", () => {
    // 2 of 231 did not agree. The board is the official track, and the platform
    // signs show the same one.
    expect(trackPill(train({ track: "8", signaledTrack: "7" }), 20, true)).toEqual({
      text: "Track 8",
      tone: "accent",
    });
  });

  it("does not call a track overdue when the signal already has it", () => {
    // A late board is not news when you can see the train.
    const pill = trackPill(
      train({ signaledTrack: "7" }),
      TRACK_OVERDUE_MINUTES,
      true,
    );

    expect(pill?.text).toBe("Track 7 (likely)");
    expect(pill?.tone).toBe("accent");
  });

  it("stays quiet when the station is posting no tracks at all", () => {
    // If not, all trains at a station with no tracks would show as overdue all
    // evening. A station that shows no tracks tells you nothing.
    expect(trackPill(train(), 2, false)).toEqual({
      text: "Track not posted",
      tone: "muted",
    });
  });

  it("calls a missing track overdue once inside the threshold", () => {
    const pill = trackPill(train(), TRACK_OVERDUE_MINUTES, true);

    expect(pill?.text).toContain("overdue");
    expect(pill?.tone).toBe("bad");
  });

  it("is merely informational a minute outside it", () => {
    // This checks the direction of the comparison. Only that direction makes
    // "your platform is late" different from "wait a moment".
    const pill = trackPill(train(), TRACK_OVERDUE_MINUTES + 1, true);

    expect(pill?.tone).toBe("muted");
    expect(pill?.text).not.toContain("overdue");
  });

  it("estimates against the median posting time", () => {
    // The median at New York Penn is 8.8 minutes, so for a train that leaves in
    // 20 minutes, you wait about 11 minutes.
    expect(trackPill(train(), 20, true)?.text).toBe("Track due in ~11 min");
  });

  it("declines to estimate beyond the horizon", () => {
    expect(trackPill(train(), 40, true)?.text).toBe("Track not posted yet");
  });

  it("says nothing about the platform of a cancelled train", () => {
    // We found this when we looked at the card. `Track not posted yet` was next
    // to a red `Cancelled`. That looks like two messages, but the first is not a
    // fact about that train: it will never get a platform. The YAML card that
    // this replaces shows the same thing.
    const scrapped = train({ status: "cancelled", statusText: "Cancelled" });

    expect(trackPill(scrapped, 20, true)).toBeNull();
  });

  it("still shows a platform a cancelled train had been given", () => {
    // A train cancelled after the track was shown is a different case: people
    // are already on the platform.
    const scrapped = train({ status: "cancelled", track: "4" });

    expect(trackPill(scrapped, 2, true)?.text).toBe("Track 4");
  });

  it("suppresses a stale signaled track when the train is cancelled", () => {
    // RailData keeps platform data until a train leaves the board. A green
    // "Track 7 (likely)" next to a red "Cancelled" does not agree with it.
    const scrapped = train({
      status: "cancelled",
      statusText: "Cancelled",
      signaledTrack: "7",
    });

    expect(trackPill(scrapped, 10, true)).toBeNull();
  });
});

describe("the board's track cell", () => {
  it("carries the bare number with an accessible label", () => {
    expect(trackCell(train({ track: "4" }), 20, true)).toEqual({
      text: "4",
      tone: "accent",
      label: "Track 4",
    });
  });

  it("carries a signaled platform with a question mark and label", () => {
    expect(trackCell(train({ signaledTrack: "7" }), 20, true)).toEqual({
      text: "7?",
      tone: "accent",
      label: "Track 7 (likely)",
    });
  });

  it("warns when the track is overdue", () => {
    expect(trackCell(train(), 1, true)).toEqual({
      text: "⚠️",
      tone: "bad",
      label: "Track overdue",
    });
  });

  it("does not warn when the signal already has the platform", () => {
    expect(trackCell(train({ signaledTrack: "7" }), 1, true).text).toBe("7?");
  });

  it("shows a dash rather than a warning when nothing is posted", () => {
    expect(trackCell(train(), 1, false)).toEqual({
      text: "—",
      tone: "muted",
      label: "Track not posted",
    });
  });

  it("does not call a cancelled train's missing track overdue", () => {
    const scrapped = train({ status: "cancelled" });

    expect(trackCell(scrapped, 1, true)).toEqual({
      text: "—",
      tone: "muted",
      label: "Track not posted",
    });
  });

  it("suppresses a stale signaled track on a cancelled train", () => {
    const scrapped = train({ status: "cancelled", signaledTrack: "7" });

    expect(trackCell(scrapped, 10, true)).toEqual({
      text: "—",
      tone: "muted",
      label: "Track not posted",
    });
  });
});

describe("the status pill", () => {
  it("says nothing when the operator does not", () => {
    expect(statusPill(train())).toBeNull();
  });

  it("reads a cancellation as bad", () => {
    const pill = statusPill(
      train({ status: "cancelled", statusText: "Cancelled" }),
    );

    expect(pill).toEqual({ text: "Cancelled", tone: "bad" });
  });

  it("reads a delay as degraded rather than broken", () => {
    const pill = statusPill(
      train({ statusText: "12 min late", delayMinutes: 12 }),
    );

    expect(pill).toEqual({ text: "12 min late", tone: "warn" });
  });

  it("carries the real delay, never a rounded one", () => {
    // The disruption blueprint puts delays into groups to decide if it sends a
    // message. Those groups are only for comparison, and must never be shown.
    expect(
      statusPill(train({ statusText: "12 min late", delayMinutes: 12 }))?.text,
    ).toBe("12 min late");
  });
});

describe("the crowding pill", () => {
  it("stays silent on a train that is not full", () => {
    expect(crowdingPill(train({ crowding: "light" }))).toBeNull();
    expect(crowdingPill(train({ crowding: null }))).toBeNull();
  });

  it("speaks up once it is worth knowing", () => {
    expect(crowdingPill(train({ crowding: "heavy" }))?.text).toBe("Busy");
    expect(crowdingPill(train({ crowding: "moderate" }))?.text).toBe(
      "Filling up",
    );
  });
});

describe("the colour the whole card is tinted with", () => {
  it("takes the worst thing on the card", () => {
    const pills: Pill[] = [
      { text: "Track 4", tone: "accent" },
      { text: "Cancelled", tone: "bad" },
      { text: "Filling up", tone: "muted" },
    ];

    expect(cardMood(pills)).toBe("bad");
  });

  it("is calm when nothing is wrong", () => {
    expect(cardMood([{ text: "Track 4", tone: "accent" }])).toBe("accent");
  });

  it("does not treat an unposted track as news", () => {
    // Muted is the normal state of a board for most of the day. If it had
    // priority, the card would be grey each evening before the tracks show.
    expect(cardMood([{ text: "Track not posted", tone: "muted" }])).toBe(
      "accent",
    );
  });

  it("ignores the pills that were not shown", () => {
    expect(cardMood([null, { text: "12 min late", tone: "warn" }])).toBe("warn");
  });

  it("cannot contradict the pills it is derived from", () => {
    // This is why the tint comes from the pills, not from the status again: a
    // red card with nothing red on it is worse than no tint.
    const late = train({ statusText: "12 min late", delayMinutes: 12 });
    const pills = [trackPill(late, 20, true), statusPill(late)];

    const mood = cardMood(pills);

    expect(pills.some((pill) => pill?.tone === mood)).toBe(true);
  });
});

describe("where to stand", () => {
  it("names the emptier end", () => {
    const cars = [
      { position: "front", crowding: "light" },
      { position: "back", crowding: "heavy" },
    ];

    expect(emptiestCars(cars)).toBe("front");
  });

  it("says nothing about an evenly loaded train", () => {
    // Three cars that all show "light" are three facts and no decision.
    const cars = [
      { position: "front", crowding: "light" },
      { position: "middle", crowding: "light" },
      { position: "back", crowding: "light" },
    ];

    expect(emptiestCars(cars)).toBeNull();
  });

  it("ignores cars with no position to stand at", () => {
    const cars = [
      { position: null, crowding: "light" },
      { position: "back", crowding: "heavy" },
    ];

    expect(emptiestCars(cars)).toBeNull();
  });

  it("says nothing when no crowding was reported", () => {
    expect(emptiestCars([{ position: "front", crowding: null }])).toBeNull();
  });
});
