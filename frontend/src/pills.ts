import type { CarDetail, Departure } from "./types.js";

/**
 * The style of a pill, not its text.
 *
 * The YAML dashboard could not name these. A markdown card cannot have a
 * class, so the Markdown around the backticks set the color:
 * `**\`Cancelled\`**` was red because `strong > code` was red, and
 * `~~\`12 min late\`~~` was amber, with the strikethrough removed in CSS. It
 * worked, but the file header needed a paragraph to explain it, and it needed
 * card-mod to change styles inside a shadow root.
 */
export type Tone = "accent" | "bad" | "warn" | "muted";

export interface Pill {
  text: string;
  tone: Tone;
  /** Accessible name and tooltip when `text` is short or a symbol. */
  label?: string;
}

/**
 * Inside this many minutes, a missing track is a problem, not a wait.
 *
 * New York Penn shows NJ Transit tracks a median of 8.8 minutes before
 * departure, with an interquartile range of 1.9 minutes (n=236). This must
 * be the same as the integration's `TRACK_OVERDUE_LEAD`, which fires the
 * event that this pill shows. `tests/test_frontend.py` fails if they are
 * different.
 */
export const TRACK_OVERDUE_MINUTES = 6;

/** After the usual time for a track, "not yet" is no longer good news. */
const TRACK_DUE_MINUTES = 10;

/** After this, there is no useful estimate. */
const TRACK_ESTIMATE_HORIZON = 25;

/**
 * What to show about a platform that is not announced.
 *
 * `posting` is the important part. Without it, all trains at a station with
 * no tracks would show as overdue all night.
 */
export function trackPill(
  departure: Departure,
  minutes: number,
  posting: boolean,
): Pill | null {
  if (departure.track) {
    return { text: `Track ${departure.track}`, tone: "accent" };
  }
  // A cancelled train never gets a platform. So an old signal track and "Track
  // not posted yet" are not facts about it. Next to a red `Cancelled`, each
  // one looks like a second message that does not agree.
  if (departure.status === "cancelled") {
    return null;
  }
  // The signal system shows the train on a platform that the board has not
  // announced. It was correct 229 times out of 231, so it gets the accent
  // color. But it is marked, because a "7" that changes to "8" with no warning
  // is worse than a "7 (likely)" that changes. It also has priority over the
  // overdue warning below: a late board is not news when you can already see
  // where the train is.
  if (departure.signaledTrack) {
    return { text: `Track ${departure.signaledTrack} (likely)`, tone: "accent" };
  }
  if (!posting) {
    return { text: "Track not posted", tone: "muted" };
  }
  if (minutes <= TRACK_OVERDUE_MINUTES) {
    return { text: "⚠️ Track overdue", tone: "bad" };
  }
  if (minutes <= TRACK_DUE_MINUTES) {
    return { text: "Track due any minute", tone: "muted" };
  }
  if (minutes <= TRACK_ESTIMATE_HORIZON) {
    const away = minutes - (TRACK_DUE_MINUTES - 1);
    return { text: `Track due in ~${away} min`, tone: "muted" };
  }
  return { text: "Track not posted yet", tone: "muted" };
}

/** The short track cell for the board table. */
export function trackCell(
  departure: Departure,
  minutes: number,
  posting: boolean,
): Pill {
  if (departure.track) {
    return {
      text: departure.track,
      tone: "accent",
      label: `Track ${departure.track}`,
    };
  }
  if (departure.status === "cancelled") {
    return { text: "—", tone: "muted", label: "Track not posted" };
  }
  if (departure.signaledTrack) {
    return {
      text: `${departure.signaledTrack}?`,
      tone: "accent",
      label: `Track ${departure.signaledTrack} (likely)`,
    };
  }
  if (posting && minutes <= TRACK_OVERDUE_MINUTES) {
    return { text: "⚠️", tone: "bad", label: "Track overdue" };
  }
  return { text: "—", tone: "muted", label: "Track not posted" };
}

/** NJ Transit's own status text, with a color for how bad it is. */
export function statusPill(departure: Departure): Pill | null {
  if (!departure.statusText) {
    return null;
  }
  if (departure.status === "cancelled") {
    return { text: departure.statusText, tone: "bad" };
  }
  if (departure.delayMinutes) {
    return { text: departure.statusText, tone: "warn" };
  }
  return { text: departure.statusText, tone: "muted" };
}

/** Show a pill only when it would change where you stand. */
export function crowdingPill(departure: Departure): Pill | null {
  if (departure.crowding === "heavy") {
    return { text: "Busy", tone: "warn" };
  }
  if (departure.crowding === "moderate") {
    return { text: "Filling up", tone: "muted" };
  }
  return null;
}

/** How strong each tone is, to find the worst thing on the card. */
const SEVERITY: Record<Tone, number> = { muted: 0, accent: 1, warn: 2, bad: 3 };

/**
 * The one color that tints the whole card.
 *
 * People read the card from a distance on a platform. At that distance, a
 * pill is too small to see. So the card background shows the worst thing on
 * it. The tint comes from the pills, not directly from the status, so the
 * tint always agrees with the pills.
 *
 * `muted` is never used: "no track posted" is the normal state of a board for
 * most of the day, and is not news.
 */
export function cardMood(pills: (Pill | null)[]): Tone {
  let worst: Tone = "accent";
  for (const pill of pills) {
    if (pill && SEVERITY[pill.tone] > SEVERITY[worst]) {
      worst = pill.tone;
    }
  }
  return worst;
}

const RANK: Record<string, number> = { light: 0, moderate: 1, heavy: 2 };

/**
 * Where to stand, and only when another place would be better.
 *
 * "Front light · Middle light · Back light" gives three facts and no
 * decision, so a train that is evenly full shows nothing.
 */
export function emptiestCars(cars: CarDetail[]): string | null {
  let best: string | null = null;
  let low = Infinity;
  let high = -Infinity;

  for (const car of cars) {
    const rank = car.crowding ? RANK[car.crowding] : undefined;
    if (rank === undefined || !car.position) {
      continue;
    }
    if (rank < low) {
      low = rank;
      best = car.position;
    }
    high = Math.max(high, rank);
  }

  return best !== null && high > low ? best : null;
}
