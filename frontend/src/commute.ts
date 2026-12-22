import type {
  CarDetail,
  Departure,
  HassEntity,
  HomeAssistant,
} from "./types.js";

/** States that mean "there is no value here", as in the YAML dashboard. */
const NOTHING = new Set(["unknown", "unavailable", "none", ""]);

/** The maximum number of departure sensors that the integration makes. */
const MAX_DEPARTURES = 10;

export interface Commute {
  /** Departure sensors in board order: next first, then 2, 3, ... */
  departures: string[];
  /** The next *favorite* departure, if the integration made one. */
  favorite: string | null;
  /** How far the followed train has gone. */
  progress: string | null;
}

function isNothing(state: string | undefined): boolean {
  return state === undefined || NOTHING.has(state);
}

/** Return the number at the end of `..._departure_7`, for sorting. */
function trailingIndex(entityId: string): number {
  const match = /_(\d+)$/.exec(entityId);
  return match ? Number(match[1]) : 0;
}

/**
 * Find the other entities of a commute from one of them.
 *
 * The YAML dashboard pasted the commute name into each card and made the
 * entity IDs from it. So if you renamed an entity, the dashboard stopped
 * working with no error. Here, the entity registry gives the correct answer:
 * the sensors have the same device, and each one has a translation key that
 * tells what it is.
 *
 * If the registry fails, the code still makes the IDs from the prefix. The
 * registry can only give what it has. An entity that was changed before this
 * integration set translation keys, or a `hass` object in a test, can have no
 * registry entry.
 */
export function resolveCommute(
  hass: HomeAssistant,
  entityId: string,
): Commute {
  const byDevice = fromDevice(hass, entityId);
  const byPrefix = fromPrefix(hass, entityId);

  // Use the registry first, but not if it shows one train and the prefix shows
  // three. A device that has no numbered departures gives no useful data, for
  // any reason.
  if (byDevice && byDevice.departures.length >= byPrefix.departures.length) {
    return byDevice;
  }
  return {
    departures: byPrefix.departures,
    favorite: byPrefix.favorite ?? byDevice?.favorite ?? null,
    progress: byPrefix.progress ?? byDevice?.progress ?? null,
  };
}

function fromDevice(hass: HomeAssistant, entityId: string): Commute | null {
  const device = hass.entities?.[entityId]?.device_id;
  if (!device) {
    return null;
  }

  const siblings = Object.values(hass.entities).filter(
    (entry) => entry.device_id === device,
  );
  const withKey = (key: string): string[] =>
    siblings
      .filter((entry) => entry.translation_key === key)
      .map((entry) => entry.entity_id);

  const numbered = withKey("departure").sort(
    (a, b) => trailingIndex(a) - trailingIndex(b),
  );
  const departures = [...withKey("next_departure"), ...numbered];
  if (!departures.length) {
    return null;
  }

  return {
    departures,
    favorite: withKey("next_favorite")[0] ?? null,
    progress: withKey("stops_away")[0] ?? null,
  };
}

function fromPrefix(hass: HomeAssistant, entityId: string): Commute {
  const prefix = entityId.replace(/_next_departure$/, "");
  const exists = (id: string): string | null => (hass.states[id] ? id : null);

  const departures = [entityId];
  for (let index = 2; index <= MAX_DEPARTURES; index++) {
    const sibling = exists(`${prefix}_departure_${index}`);
    if (sibling) {
      departures.push(sibling);
    }
  }

  return {
    departures,
    favorite: exists(`${prefix}_next_favorite`),
    progress: exists(`${prefix}_stops_away`),
  };
}

function text(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

/** Read one departure sensor. Return null when it does not show a train. */
export function readDeparture(
  hass: HomeAssistant,
  entityId: string,
): Departure | null {
  const entity: HassEntity | undefined = hass.states[entityId];
  if (!entity || isNothing(entity.state)) {
    return null;
  }

  const scheduled = new Date(entity.state);
  if (Number.isNaN(scheduled.getTime())) {
    return null;
  }

  const attributes = entity.attributes ?? {};
  const delay = attributes.delay_minutes;
  const cars = Array.isArray(attributes.cars)
    ? (attributes.cars as CarDetail[])
    : [];
  const alerts = Array.isArray(attributes.alerts)
    ? (attributes.alerts as unknown[]).filter(
        (alert): alert is string => typeof alert === "string",
      )
    : [];

  return {
    entityId,
    scheduled,
    trainId: text(attributes.train_id),
    favorite: attributes.favorite === true,
    track: text(attributes.track),
    signaledTrack: text(attributes.signaled_track),
    status: text(attributes.status),
    statusText: text(attributes.status_text),
    delayMinutes: typeof delay === "number" ? delay : null,
    crowding: text(attributes.crowding),
    cars,
    alerts,
  };
}

export type BoardStatus = "ok" | "missing" | "unavailable";

/**
 * Tell an outage or a wrong entity from a board with no trains at night.
 *
 * `unknown` means that the integration works and no trains are scheduled in
 * the lookahead window. `unavailable` means that the feed is not available (or
 * RailData sign-in failed). A missing state means that the configured entity
 * was renamed or removed.
 */
export function boardStatus(
  hass: HomeAssistant,
  entityId: string,
  commute: Commute,
): BoardStatus {
  if (!hass.states[entityId]) {
    return "missing";
  }
  const states = commute.departures
    .map((id) => hass.states[id]?.state)
    .filter((state): state is string => state !== undefined);
  if (states.length > 0 && states.every((state) => state === "unavailable")) {
    return "unavailable";
  }
  return "ok";
}

/** Read all departures on the board. Skip the sensors that have no train. */
export function readBoard(
  hass: HomeAssistant,
  commute: Commute,
): Departure[] {
  return commute.departures
    .map((entityId) => readDeparture(hass, entityId))
    .filter((departure): departure is Departure => departure !== null);
}

/**
 * True if this station shows tracks at this time.
 *
 * A missing track is important only when the other trains have tracks. The
 * integration uses the same check before it says that a track is overdue. A
 * station that shows no tracks tells you nothing.
 */
export function isPostingTracks(board: Departure[]): boolean {
  return board.some((departure) => departure.track !== null);
}

/**
 * Select the train for the large countdown.
 *
 * The favorite train is always used when it is on the board, *also when it is
 * cancelled*. That is the most useful thing that the card can show. But when
 * the card uses a different train, it skips cancelled trains. When it used the
 * first row with no check, it showed a large countdown to a train that did not
 * run, at the top of the page, during a line suspension. That is when people
 * look at this card most.
 */
export function pickHero(
  favorite: Departure | null,
  board: Departure[],
): { departure: Departure | null; tracking: boolean; allCancelled: boolean } {
  if (favorite) {
    return { departure: favorite, tracking: true, allCancelled: false };
  }
  const usable = board.find((departure) => departure.status !== "cancelled");
  return {
    departure: usable ?? null,
    tracking: false,
    allCancelled: !usable && board.length > 0,
  };
}
