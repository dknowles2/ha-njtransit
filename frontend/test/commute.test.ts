/**
 * Find the entities of a commute, and select the train for the card.
 *
 * The YAML dashboard did the first by pasting a name into each card. It did
 * the second wrong in an important way: it used the first row on the board
 * and did not check if that train ran. So during a line suspension, it showed
 * a large countdown to a cancelled train at the top of the page.
 */
import { describe, expect, it } from "vitest";

import {
  boardStatus,
  isPostingTracks,
  pickHero,
  readBoard,
  readDeparture,
  resolveCommute,
} from "../src/commute.js";
import { PREFIX, departure, empty, fakeHass, unavailable } from "./fixtures.js";

const AT_631 = "2026-08-09T22:31:00.000Z";
const AT_651 = "2026-08-09T22:51:00.000Z";

describe("finding the rest of the commute", () => {
  it("reads the numbered departures off the registry", () => {
    const hass = fakeHass(
      [
        departure(`${PREFIX}_next_departure`, AT_631),
        departure(`${PREFIX}_departure_2`, AT_651),
        empty(`${PREFIX}_next_favorite`),
        empty(`${PREFIX}_stops_away`),
      ],
      { registry: true },
    );

    const commute = resolveCommute(hass, `${PREFIX}_next_departure`);

    expect(commute.departures).toEqual([
      `${PREFIX}_next_departure`,
      `${PREFIX}_departure_2`,
    ]);
    expect(commute.favorite).toBe(`${PREFIX}_next_favorite`);
    expect(commute.progress).toBe(`${PREFIX}_stops_away`);
  });

  it("survives entities being renamed", () => {
    // This is why we use the registry. If you renamed one of these in the UI, the
    // YAML dashboard became empty with no error, because each card made the IDs
    // from a commute name that you pasted.
    const hass = fakeHass(
      [
        departure("sensor.my_train", AT_631),
        departure("sensor.the_one_after", AT_651),
        empty("sensor.the_usual"),
      ],
      {
        registry: true,
        keys: {
          "sensor.my_train": "next_departure",
          "sensor.the_one_after": "departure",
          "sensor.the_usual": "next_favorite",
        },
      },
    );

    const commute = resolveCommute(hass, "sensor.my_train");

    expect(commute.departures).toEqual([
      "sensor.my_train",
      "sensor.the_one_after",
    ]);
    expect(commute.favorite).toBe("sensor.the_usual");
  });

  it("orders the tenth departure after the second", () => {
    // If you sort them as text, `_departure_10` comes before `_departure_2`, so
    // the board would show the last train second. The integration permits up to
    // ten.
    const ids = [2, 3, 10].map((n) => `${PREFIX}_departure_${n}`);
    const hass = fakeHass(
      [
        departure(`${PREFIX}_next_departure`, AT_631),
        ...ids.map((id) => departure(id, AT_651)),
      ],
      { registry: true },
    );

    expect(resolveCommute(hass, `${PREFIX}_next_departure`).departures).toEqual([
      `${PREFIX}_next_departure`,
      `${PREFIX}_departure_2`,
      `${PREFIX}_departure_3`,
      `${PREFIX}_departure_10`,
    ]);
  });

  it("falls back to the entity ids when there is no registry entry", () => {
    const hass = fakeHass([
      departure(`${PREFIX}_next_departure`, AT_631),
      departure(`${PREFIX}_departure_2`, AT_651),
      empty(`${PREFIX}_next_favorite`),
    ]);

    const commute = resolveCommute(hass, `${PREFIX}_next_departure`);

    expect(commute.departures).toEqual([
      `${PREFIX}_next_departure`,
      `${PREFIX}_departure_2`,
    ]);
    expect(commute.favorite).toBe(`${PREFIX}_next_favorite`);
  });

  it("prefers the entity ids when the registry can only see one train", () => {
    // A registry entry with no translation key (an entity that was changed before
    // the integration set keys) finds a device with only one departure. If the
    // card used it, the rest of the board would be lost with no error. So the
    // longer result is used.
    const hass = fakeHass(
      [
        departure(`${PREFIX}_next_departure`, AT_631),
        departure(`${PREFIX}_departure_2`, AT_651),
      ],
      { registry: true, keys: { [`${PREFIX}_departure_2`]: "" } },
    );

    expect(resolveCommute(hass, `${PREFIX}_next_departure`).departures).toEqual([
      `${PREFIX}_next_departure`,
      `${PREFIX}_departure_2`,
    ]);
  });
});

describe("reading a departure", () => {
  it("reports nothing for a sensor with no train", () => {
    const hass = fakeHass([empty(`${PREFIX}_next_departure`)]);

    expect(readDeparture(hass, `${PREFIX}_next_departure`)).toBeNull();
  });

  it("drops the empty sensors from the board", () => {
    const hass = fakeHass([
      departure(`${PREFIX}_next_departure`, AT_631),
      empty(`${PREFIX}_departure_2`),
    ]);
    const commute = resolveCommute(hass, `${PREFIX}_next_departure`);

    expect(readBoard(hass, commute)).toHaveLength(1);
  });

  it("keeps a track only when it is a real one", () => {
    const hass = fakeHass([
      departure(`${PREFIX}_next_departure`, AT_631, { track: "4" }),
      departure(`${PREFIX}_departure_2`, AT_651, { track: null }),
    ]);
    const board = readBoard(hass, resolveCommute(hass, `${PREFIX}_next_departure`));

    expect(board[0].track).toBe("4");
    expect(board[1].track).toBeNull();
    expect(isPostingTracks(board)).toBe(true);
  });

  it("knows a station posting nothing from one posting some", () => {
    const hass = fakeHass([departure(`${PREFIX}_next_departure`, AT_631)]);
    const board = readBoard(hass, resolveCommute(hass, `${PREFIX}_next_departure`));

    expect(isPostingTracks(board)).toBe(false);
  });
});

describe("choosing the train the card counts down to", () => {
  const cancelled = (id: string, at: string) =>
    departure(id, at, { status: "cancelled", status_text: "Cancelled" });

  it("skips a cancelled train when falling back to the next one out", () => {
    const hass = fakeHass([
      cancelled(`${PREFIX}_next_departure`, AT_631),
      departure(`${PREFIX}_departure_2`, AT_651),
    ]);
    const board = readBoard(hass, resolveCommute(hass, `${PREFIX}_next_departure`));

    const { departure: hero, allCancelled } = pickHero(null, board);

    expect(hero?.entityId).toBe(`${PREFIX}_departure_2`);
    expect(allCancelled).toBe(false);
  });

  it("still shows the favourite when the favourite is cancelled", () => {
    // Not filtered, on purpose. If the train that you planned to take is
    // cancelled, that is the most important thing that the card can show.
    const hass = fakeHass([
      cancelled(`${PREFIX}_next_favorite`, AT_631),
      departure(`${PREFIX}_next_departure`, AT_651),
    ]);
    const favorite = readDeparture(hass, `${PREFIX}_next_favorite`);
    const board = readBoard(hass, resolveCommute(hass, `${PREFIX}_next_departure`));

    const { departure: hero, tracking } = pickHero(favorite, board);

    expect(hero?.entityId).toBe(`${PREFIX}_next_favorite`);
    expect(tracking).toBe(true);
  });

  it("says every departure is cancelled rather than nothing is scheduled", () => {
    // These are two different messages. The second one seems to say "look again
    // later", but the truth is "find a different way to go".
    const hass = fakeHass([
      cancelled(`${PREFIX}_next_departure`, AT_631),
      cancelled(`${PREFIX}_departure_2`, AT_651),
    ]);
    const board = readBoard(hass, resolveCommute(hass, `${PREFIX}_next_departure`));

    const { departure: hero, allCancelled } = pickHero(null, board);

    expect(hero).toBeNull();
    expect(allCancelled).toBe(true);
  });

  it("does not claim cancellations when the board is simply empty", () => {
    expect(pickHero(null, []).allCancelled).toBe(false);
  });
});

describe("board availability", () => {
  it("reports missing when the configured entity is not in hass", () => {
    const hass = fakeHass([]);
    const commute = resolveCommute(hass, `${PREFIX}_next_departure`);

    expect(boardStatus(hass, `${PREFIX}_next_departure`, commute)).toBe(
      "missing",
    );
  });

  it("reports unavailable when every departure sensor is unavailable", () => {
    const hass = fakeHass([
      unavailable(`${PREFIX}_next_departure`),
      unavailable(`${PREFIX}_departure_2`),
    ]);
    const commute = resolveCommute(hass, `${PREFIX}_next_departure`);

    expect(boardStatus(hass, `${PREFIX}_next_departure`, commute)).toBe(
      "unavailable",
    );
  });

  it("reports ok when sensors are unknown (quiet overnight board)", () => {
    const hass = fakeHass([
      empty(`${PREFIX}_next_departure`),
      empty(`${PREFIX}_departure_2`),
    ]);
    const commute = resolveCommute(hass, `${PREFIX}_next_departure`);

    expect(boardStatus(hass, `${PREFIX}_next_departure`, commute)).toBe("ok");
  });

  it("reports ok when at least one departure sensor has a train", () => {
    const hass = fakeHass([
      departure(`${PREFIX}_next_departure`, AT_631),
      unavailable(`${PREFIX}_departure_2`),
    ]);
    const commute = resolveCommute(hass, `${PREFIX}_next_departure`);

    expect(boardStatus(hass, `${PREFIX}_next_departure`, commute)).toBe("ok");
  });
});
