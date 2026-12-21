import { LitElement, html, nothing } from "lit";
import type { TemplateResult } from "lit";
import { customElement, property, state } from "lit/decorators.js";

import type { DeparturesCardConfig, HomeAssistant } from "./types.js";

// Departure sensors (`DepartureSensor` and `FavoriteDepartureSensor`) are
// the only timestamp sensors of the integration. So a filter on
// `device_class` hides Delay, Crowding, Alerts and Stops away. If you select
// `..._departure_3`, it still works: the card finds the commute from the
// device, not from the sensor that you selected.
const SCHEMA = [
  {
    name: "entity",
    required: true,
    selector: {
      entity: {
        integration: "njtransit",
        domain: "sensor",
        device_class: "timestamp",
      },
    },
  },
  { name: "title", selector: { text: {} } },
];

const LABELS: Record<string, string> = {
  entity: "Commute (any departure sensor)",
  title: "Heading (optional)",
};

@customElement("njtransit-departures-editor")
export class NJTransitDeparturesEditor extends LitElement {
  @property({ attribute: false }) public hass?: HomeAssistant;

  @state() private _config?: DeparturesCardConfig;

  public setConfig(config: DeparturesCardConfig): void {
    this._config = config;
  }

  protected override render(): TemplateResult | typeof nothing {
    if (!this.hass || !this._config) {
      return nothing;
    }

    return html`
      <ha-form
        .hass=${this.hass}
        .data=${this._config}
        .schema=${SCHEMA}
        .computeLabel=${(field: { name: string }) =>
          LABELS[field.name] ?? field.name}
        @value-changed=${this._changed}
      ></ha-form>
    `;
  }

  private _changed(event: CustomEvent): void {
    this.dispatchEvent(
      new CustomEvent("config-changed", {
        detail: { config: event.detail.value },
        bubbles: true,
        composed: true,
      }),
    );
  }
}

declare global {
  interface HTMLElementTagNameMap {
    "njtransit-departures-editor": NJTransitDeparturesEditor;
  }
}
