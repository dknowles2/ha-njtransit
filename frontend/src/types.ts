// The parts of Home Assistant's frontend objects that this card reads.
//
// They are declared here, not imported. `home-assistant-js-websocket` and the
// frontend's own `types.ts` are not published as a package that a custom card
// can use, and a copy of all the definitions would tie us to one release. A
// small structural type is smaller, and works better when those types
// change.

export interface HassEntity {
  entity_id: string;
  state: string;
  attributes: Record<string, unknown>;
  last_changed: string;
  last_updated: string;
}

/** An entity registry entry, as the frontend gives it to cards. */
export interface EntityRegistryDisplayEntry {
  entity_id: string;
  device_id?: string;
  translation_key?: string;
  platform?: string;
}

export interface HomeAssistant {
  states: Record<string, HassEntity>;
  entities: Record<string, EntityRegistryDisplayEntry>;
  locale?: { language: string };
  language?: string;
}

export interface DeparturesCardConfig {
  type: string;
  /** The commute's `next_departure` sensor. The card finds all else from it. */
  entity?: string;
  /** Optional. Replaces the card's heading. */
  title?: string;
}

/** The crowding of one car, as the departure sensors give it. */
export interface CarDetail {
  number?: string | null;
  position?: string | null;
  crowding?: string | null;
}

/** A departure, read from the state and attributes of a sensor. */
export interface Departure {
  entityId: string;
  /** The scheduled departure. Null when the sensor has nothing to show. */
  scheduled: Date;
  trainId: string | null;
  favorite: boolean;
  track: string | null;
  /**
   * The platform where the signal system shows the train, before the board
   * shows a track. Only with the RailData source, at New York Penn. Null at
   * all other places.
   */
  signaledTrack: string | null;
  status: string | null;
  statusText: string | null;
  delayMinutes: number | null;
  crowding: string | null;
  cars: CarDetail[];
  alerts: string[];
}
