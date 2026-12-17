// DEWALT tag card for Home Assistant. Plain ES module, no build step.
// Served by the dewalt_toolconnect integration; nothing to add by hand.

const DOMAIN = "dewalt_toolconnect";
const CARD = "dewalt-tag-card";
// A set-up tag checks in about every 6 seconds. The sensors go unavailable
// after Home Assistant's own timeout, so "away" is read from that.
const STALE_SECONDS = 15 * 60;

const HEALTH_WORDS = {
  excellent: "Battery excellent",
  good: "Battery good",
  low: "Battery low",
  critical: "Battery critical",
};

function deviceEntities(hass, deviceId) {
  const out = {};
  if (!hass || !deviceId) return out;
  for (const entry of Object.values(hass.entities || {})) {
    if (entry.device_id !== deviceId || entry.platform !== DOMAIN) continue;
    const id = entry.entity_id;
    const state = hass.states[id];
    const dc = state && state.attributes ? state.attributes.device_class : undefined;
    const key =
      entry.translation_key ||
      (id.startsWith("button.") ? "identify" : null) ||
      (dc === "temperature" ? "temperature" : null) ||
      (dc === "signal_strength" ? "signal_strength" : null);
    if (key) out[key] = id;
  }
  return out;
}

function firstDevice(hass) {
  for (const entry of Object.values((hass && hass.entities) || {})) {
    if (entry.platform === DOMAIN && entry.device_id) return entry.device_id;
  }
  return "";
}

function ago(date, now) {
  const s = Math.max(0, Math.round((now - date) / 1000));
  if (s < 60) return "just now";
  const m = Math.round(s / 60);
  if (m < 60) return `${m} min ago`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h} h ago`;
  return `${Math.round(h / 24)} d ago`;
}

function clock(date, hass) {
  try {
    return date.toLocaleTimeString((hass.locale && hass.locale.language) || undefined, {
      hour: "numeric",
      minute: "2-digit",
    });
  } catch (_e) {
    return date.toLocaleTimeString();
  }
}

function esc(text) {
  return String(text).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

const STYLE = `
:host { display: block; }
ha-card {
  container-type: inline-size;
  padding: var(--ha-space-4, 16px);
  display: flex; flex-direction: column; gap: var(--ha-space-3, 12px);
  font-family: var(--ha-font-family-body, inherit);
  color: var(--primary-text-color);
}
.head { display: flex; align-items: center; gap: var(--ha-space-3, 12px); min-width: 0; }
.icon {
  flex: none; width: 40px; height: 40px; border-radius: 50%;
  display: grid; place-items: center;
  color: var(--dw-accent);
  background: color-mix(in srgb, var(--dw-accent) 16%, transparent);
  transition: color var(--ha-animation-duration-normal, 250ms), background var(--ha-animation-duration-normal, 250ms);
}
.away .icon { --dw-accent: var(--disabled-text-color, #9e9e9e); }
.titles { min-width: 0; flex: 1; }
.name {
  font-size: var(--ha-font-size-l, 16px); font-weight: var(--ha-font-weight-medium, 500); line-height: 1.3;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
}
.status {
  font-size: var(--ha-font-size-s, 12px); color: var(--secondary-text-color); line-height: 1.4;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
}
.chip {
  flex: none; display: inline-flex; align-items: center; gap: 4px;
  font-size: var(--ha-font-size-s, 12px); font-weight: var(--ha-font-weight-medium, 500);
  padding: 4px 10px; border-radius: 999px; line-height: 1.4;
  border: 1px solid var(--divider-color, rgba(127,127,127,.3));
  color: var(--secondary-text-color); background: none; cursor: pointer;
  font-family: inherit; font-variant-numeric: tabular-nums;
}
.chip ha-icon { --mdc-icon-size: 16px; }
.chip.low { color: var(--warning-color, #ffa600); border-color: color-mix(in srgb, var(--warning-color, #ffa600) 40%, transparent); }
.chip.critical { color: var(--error-color, #db4437); border-color: color-mix(in srgb, var(--error-color, #db4437) 40%, transparent); }
.row { display: flex; align-items: center; gap: var(--ha-space-2, 8px); flex-wrap: wrap; justify-content: space-between; }
.facts { display: flex; gap: var(--ha-space-2, 8px); flex-wrap: wrap; min-width: 0; }
.held { color: var(--dw-accent); border-color: color-mix(in srgb, var(--dw-accent) 50%, transparent); background: color-mix(in srgb, var(--dw-accent) 12%, transparent); }
.find {
  display: inline-flex; align-items: center; gap: 6px; min-height: 44px; padding: 0 16px; margin-left: auto;
  border-radius: 22px; border: none; cursor: pointer; font-family: inherit;
  font-size: var(--ha-font-size-m, 14px); font-weight: var(--ha-font-weight-medium, 500);
  color: var(--dw-accent); background: color-mix(in srgb, var(--dw-accent) 16%, transparent);
}
.find[disabled] { opacity: .6; cursor: default; }
.find ha-icon { --mdc-icon-size: 20px; }
button:focus-visible, .setup:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
.note { font-size: var(--ha-font-size-s, 12px); color: var(--secondary-text-color); min-height: 1em; }
.note.error { color: var(--error-color, #db4437); }
.setup {
  display: flex; align-items: center; gap: 8px; text-decoration: none; cursor: pointer;
  font-size: var(--ha-font-size-s, 12px); color: var(--primary-color); background: none; border: none; padding: 8px 0; font-family: inherit; min-height: 44px; text-align: left;
}
.stale .facts, .stale .chip { opacity: .6; }
.empty { color: var(--secondary-text-color); font-size: var(--ha-font-size-m, 14px); }
@media (prefers-reduced-motion: no-preference) {
  .held ha-icon { animation: dw-pulse 1s ease-in-out infinite; }
}
@keyframes dw-pulse { 50% { opacity: .35; } }
@container (max-width: 240px) {
  .icon { display: none; }
  .head { gap: var(--ha-space-2, 8px); }
}
@container (max-width: 320px) {
  .find .label { display: none; }
  .find { padding: 0; width: 44px; justify-content: center; }
}
`;

class DewaltTagCard extends HTMLElement {
  static getConfigForm() {
    return {
      schema: [
        { name: "device", required: true, selector: { device: { filter: { integration: DOMAIN } } } },
        { name: "name", selector: { text: {} } },
        { name: "show_temperature", selector: { boolean: {} } },
      ],
      computeLabel: (s) =>
        ({ device: "Tag", name: "Name", show_temperature: "Show temperature" })[s.name],
      computeHelper: (s) =>
        s.name === "name" ? "Leave empty to use the tag's name." : undefined,
      assertConfig: (config) => {
        if (!config.device) throw new Error("Pick a tag.");
      },
    };
  }

  static getStubConfig(hass) {
    return { device: firstDevice(hass) };
  }

  setConfig(config) {
    if (!config || !config.device) throw new Error("Pick a tag in the card settings.");
    this._config = { show_temperature: false, ...config };
    this._note = "";
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  getCardSize() {
    return 2;
  }

  getGridOptions() {
    return { columns: 6, rows: 2, min_columns: 4, min_rows: 2 };
  }

  _state(id) {
    return id && this._hass ? this._hass.states[id] : undefined;
  }

  _moreInfo(entityId) {
    if (!entityId) return;
    this.dispatchEvent(new CustomEvent("hass-more-info", { detail: { entityId }, bubbles: true, composed: true }));
  }

  async _find(id) {
    if (this._busy) return;
    this._busy = true;
    this._note = "Connecting to the tag.";
    this._error = false;
    this._render();
    try {
      // No toast: the result shows on the card itself.
      await this._hass.callService("button", "press", { entity_id: id }, undefined, false);
      this._note = "Blinking for 10 seconds.";
    } catch (err) {
      this._note = (err && err.message) || "Could not reach the tag.";
      this._error = true;
    }
    this._busy = false;
    this._render();
  }

  _render() {
    if (!this._config || !this._hass) return;
    if (!this.shadowRoot) {
      this.attachShadow({ mode: "open" });
      this.shadowRoot.addEventListener("click", (ev) => {
        const target = ev.target.closest("[data-more], [data-find], [data-setup]");
        if (!target) return;
        if (target.dataset.find) this._find(target.dataset.find);
        else if (target.dataset.setup) {
          history.pushState(null, "", `/config/integrations/integration/${DOMAIN}`);
          window.dispatchEvent(new CustomEvent("location-changed"));
        } else this._moreInfo(target.dataset.more);
      });
    }
    const hass = this._hass;
    const ents = deviceEntities(hass, this._config.device);
    const device = (hass.devices || {})[this._config.device];
    const name = this._config.name || (device && (device.name_by_user || device.name)) || "DEWALT tag";
    const now = Date.now();

    const seenState = this._state(ents.last_seen);
    const nearState = this._state(ents.nearest_scanner);
    const healthState = this._state(ents.cell_health);
    const heldState = this._state(ents.button_held);
    const tempState = this._state(ents.temperature);
    const identify = this._state(ents.identify);
    const commissioned = this._state(ents.commissioned);
    const live = (s) => s && s.state !== "unavailable" && s.state !== "unknown";

    let mode = "live";
    let status;
    const seen = live(seenState) ? new Date(seenState.state) : null;
    if (!Object.keys(ents).length) {
      mode = "empty";
    } else if (!live(seenState) && !live(nearState)) {
      mode = "away";
      const last = seenState && seenState.last_changed ? new Date(seenState.last_changed) : null;
      status = last ? `Out of range since ${clock(last, hass)}` : "Not heard yet. Hold its button for 3 seconds to wake it.";
    } else if (seen && (now - seen) / 1000 > STALE_SECONDS) {
      mode = "stale";
      status = `Seen ${ago(seen, now)}`;
    } else {
      status = seen ? `Seen ${ago(seen, now)}` : "Seen just now";
    }
    if (mode !== "away" && mode !== "empty" && live(nearState)) status += `, near ${String(nearState.state).replace(/\s*\([0-9A-F:]{11,17}\)\s*$/i, "")}`;

    let body;
    if (mode === "empty") {
      body = `<div class="empty">This tag has no sensors yet. Keep it near a Bluetooth proxy for a minute.</div>`;
    } else {
      const health = live(healthState) ? healthState.state : null;
      const healthChip = health
        ? `<button class="chip ${health === "low" || health === "critical" ? health : ""}" data-more="${esc(ents.cell_health)}" aria-label="${esc(HEALTH_WORDS[health] || "Battery")}"><ha-icon icon="${health === "critical" ? "mdi:battery-alert-variant-outline" : health === "low" ? "mdi:battery-low" : "mdi:battery-high"}"></ha-icon>${esc(HEALTH_WORDS[health] || health)}</button>`
        : "";
      const held = heldState && heldState.state === "on";
      const facts = healthChip ? [healthChip] : [];
      if (held) facts.push(`<button class="chip held" data-more="${esc(ents.button_held)}"><ha-icon icon="mdi:gesture-tap-button"></ha-icon>Button held</button>`);
      if (this._config.show_temperature && live(tempState)) {
        const unit = tempState.attributes.unit_of_measurement || "";
        facts.push(`<button class="chip" data-more="${esc(ents.temperature)}" aria-label="Temperature ${esc(tempState.state)} ${esc(unit)}"><ha-icon icon="mdi:thermometer"></ha-icon>${esc(tempState.state)} ${esc(unit)}</button>`);
      }
      let action = "";
      if (identify) {
        const off = this._busy || mode === "away" || identify.state === "unavailable";
        action = `<button class="find" data-find="${esc(ents.identify)}" ${off ? "disabled" : ""} aria-label="Find it: blink the tag's light"><ha-icon icon="${this._busy ? "mdi:loading" : "mdi:map-marker-radius"}"></ha-icon><span class="label">Find it</span></button>`;
      } else if (commissioned) {
        facts.push(`<button class="setup" data-setup="1"><ha-icon icon="mdi:key-outline"></ha-icon>Add the password to use Find it</button>`);
      }
      body = `
        <div class="head">
          <div class="icon" aria-hidden="true"><ha-icon icon="mdi:tag-outline"></ha-icon></div>
          <div class="titles">
            <div class="name">${esc(name)}</div>
            <div class="status" role="status" aria-label="${esc(name)}: ${esc(status)}">${esc(status)}</div>
          </div>
          ${action}
        </div>
        ${facts.length ? `<div class="row"><div class="facts">${facts.join("")}</div></div>` : ""}
        ${this._note ? `<div class="note ${this._error ? "error" : ""}" aria-live="polite">${esc(this._note)}</div>` : ""}`;
    }
    const html = `<style>${STYLE}</style><ha-card class="${mode}" style="--dw-accent: var(--warning-color, #ffa600)">${body}</ha-card>`;
    // Home Assistant sends hass on every state change in the house. Only
    // rebuild when this card's content changed, so focus and taps survive.
    if (html === this._html) return;
    this._html = html;
    this.shadowRoot.innerHTML = html;
  }
}

if (!customElements.get(CARD)) customElements.define(CARD, DewaltTagCard);

window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === CARD)) {
  window.customCards.push({
    type: CARD,
    name: "DEWALT tag",
    description: "Where a DEWALT Tool Connect tag was last heard, its battery, and Find it.",
    preview: true,
    documentationURL: "https://github.com/ciaran-png/ha-dewalt-toolconnect",
    getEntitySuggestion: (hass, entityId) => {
      const entry = hass && hass.entities ? hass.entities[entityId] : undefined;
      if (!entry || entry.platform !== DOMAIN || !entry.device_id) return null;
      return { config: { type: `custom:${CARD}`, device: entry.device_id } };
    },
  });
}
