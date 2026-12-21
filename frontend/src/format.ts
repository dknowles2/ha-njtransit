import type { Departure } from "./types.js";

/**
 * The expected departure time, with the reported delay added.
 *
 * A late train continues to count down, and does not change to "Departed" or
 * "now" when the scheduled time passes while the train has not left. When NJ
 * Transit marks the train as departed, stop adding the delay.
 */
export function effectiveDeparture(departure: Departure): Date {
  if (
    departure.delayMinutes !== null &&
    departure.delayMinutes > 0 &&
    departure.status !== "departed"
  ) {
    return new Date(
      departure.scheduled.getTime() + departure.delayMinutes * 60_000,
    );
  }
  return departure.scheduled;
}

/** Whole minutes from `now` until `when`. Negative after it has passed. */
export function minutesUntil(when: Date, now: Date): number {
  return Math.round((when.getTime() - now.getTime()) / 60000);
}

// NJ Transit shows and announces times in 12-hour format. If the board shows
// `18:31` and the platform sign shows `6:31 PM`, you must convert while you
// run for a train. For this reason we set the locale on purpose.
const CLOCK = new Intl.DateTimeFormat("en-US", {
  hour: "numeric",
  minute: "2-digit",
  hour12: true,
});

/** `6:31 PM`, as the departure board writes it. */
export function formatClock(when: Date): string {
  return CLOCK.format(when);
}

/** `6:31`, for the board table, where the column header gives the context. */
export function formatShortClock(when: Date): string {
  return CLOCK.format(when).replace(/\s?[AP]M$/i, "");
}

/** The text of the large countdown: a number, or a word when the countdown ends. */
export function countdown(minutes: number): { value: string; unit: boolean } {
  if (minutes < 0) {
    return { value: "Departed", unit: false };
  }
  if (minutes === 0) {
    return { value: "Now", unit: false };
  }
  return { value: String(minutes), unit: true };
}
