// DEWALT tag card for Home Assistant. Plain ES module, no build step.
// Served by the dewalt_toolconnect integration; nothing to add by hand.

const DOMAIN = "dewalt_toolconnect";
const CARD = "dewalt-tag-card";
// A set-up tag checks in about every 6 seconds. The sensors go unavailable
// after Home Assistant's own timeout, so "away" is read from that.
const STALE_SECONDS = 15 * 60;
// How long the Find it result stays on the card. The tag is asked to blink
// for 10 seconds; an error stays longer so it can be read.
const NOTE_MS = 10 * 1000;
const ERROR_NOTE_MS = 30 * 1000;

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

// The time alone today, with the date on any other day.
function when(date, hass) {
  if (date.toDateString() === new Date().toDateString()) return clock(date, hass);
  const options = { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" };
  try {
    return date.toLocaleString((hass.locale && hass.locale.language) || undefined, options);
  } catch (_e) {
    return date.toLocaleString();
  }
}

function esc(text) {
  return String(text).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

// Shared look with the ONE-KEY tag card: same skeleton, spacing, type and
// chips. Only the accent and the data differ.
const STYLE = `
:host { display: block; }
ha-card {
  container-type: inline-size; box-sizing: border-box; height: 100%;
  padding: var(--ha-space-4, 16px);
  display: flex; flex-direction: column; gap: var(--ha-space-3, 12px);
  font-family: var(--ha-font-family-body, inherit);
  color: var(--primary-text-color);
}
.head { display: flex; align-items: center; gap: var(--ha-space-3, 12px); min-width: 0; }
.icon {
  flex: none; width: 40px; height: 40px; border-radius: 50%;
  display: grid; place-items: center;
  color: var(--tag-accent);
  background: color-mix(in srgb, var(--tag-accent) 16%, transparent);
  transition: color var(--ha-animation-duration-normal, 250ms), background var(--ha-animation-duration-normal, 250ms);
}
.away .icon { --tag-accent: var(--disabled-text-color, #9e9e9e); }
.titles { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.name {
  font-size: var(--ha-font-size-l, 16px); font-weight: var(--ha-font-weight-medium, 500); line-height: 1.3;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.status {
  font-size: var(--ha-font-size-s, 12px); color: var(--secondary-text-color); line-height: 1.4;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
}
.status .room { color: var(--primary-text-color); font-weight: var(--ha-font-weight-medium, 500); }
.compact .status { -webkit-line-clamp: 1; }
.foot { display: flex; align-items: center; gap: var(--ha-space-2, 8px); min-width: 0; padding-left: 52px; }
.head > .chip { flex: none; }
.chips { flex: 1; min-width: 0; display: flex; flex-wrap: wrap; gap: 6px; }
.chip {
  display: inline-flex; align-items: center; gap: 4px; height: 28px; box-sizing: border-box;
  padding: 0 10px 0 8px; border-radius: 14px; border: 0; cursor: pointer; white-space: nowrap;
  font-family: inherit; font-size: var(--ha-font-size-s, 12px); font-weight: var(--ha-font-weight-medium, 500);
  font-variant-numeric: tabular-nums;
  color: var(--primary-text-color);
  background: color-mix(in srgb, var(--primary-text-color) 6%, transparent);
}
.chip ha-icon { --mdc-icon-size: 16px; color: var(--secondary-text-color); }
.chip.warn { background: color-mix(in srgb, var(--warning-color, #ffa600) 18%, transparent); }
.chip.warn ha-icon { color: var(--warning-color, #ffa600); }
.chip.bad { color: var(--error-color, #db4437); background: color-mix(in srgb, var(--error-color, #db4437) 14%, transparent); }
.chip.bad ha-icon { color: inherit; }
.chip.live { background: color-mix(in srgb, var(--tag-accent) 16%, transparent); }
.chip.live ha-icon { color: var(--tag-accent); }
.find {
  flex: none; display: inline-flex; align-items: center; justify-content: center; gap: 6px;
  height: 44px; width: 44px; box-sizing: border-box; padding: 0;
  border-radius: 22px; border: 0; cursor: pointer; font-family: inherit;
  font-size: var(--ha-font-size-m, 14px); font-weight: var(--ha-font-weight-medium, 500);
  color: var(--tag-accent); background: color-mix(in srgb, var(--tag-accent) 16%, transparent);
  transition: background var(--ha-animation-duration-fast, 150ms);
}
.find .label { display: none; }
.find:hover:not([disabled]) { background: color-mix(in srgb, var(--tag-accent) 24%, transparent); }
.find[disabled] { cursor: default; opacity: .55; }
.find ha-icon { --mdc-icon-size: 20px; }
.setup {
  flex: none; display: inline-flex; align-items: center; gap: 6px; min-height: 44px; padding: 0 4px;
  border: 0; background: none; cursor: pointer; font-family: inherit; text-align: left;
  font-size: var(--ha-font-size-s, 12px); font-weight: var(--ha-font-weight-medium, 500); color: var(--primary-color);
}
.setup ha-icon { --mdc-icon-size: 18px; }
button:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
.note {
  display: flex; align-items: flex-start; gap: 8px;
  font-size: var(--ha-font-size-s, 12px); line-height: 1.45; color: var(--secondary-text-color);
  padding: 8px 12px; border-radius: 8px;
  background: color-mix(in srgb, var(--primary-text-color) 5%, transparent);
}
.note ha-icon { --mdc-icon-size: 16px; flex: none; margin-top: 1px; }
.note.error { color: var(--primary-text-color); background: color-mix(in srgb, var(--error-color, #db4437) 12%, transparent); }
.note.error ha-icon { color: var(--error-color, #db4437); }
.stale .chips, .stale .status { opacity: .6; }
.empty { font-size: var(--ha-font-size-m, 14px); color: var(--secondary-text-color); }
@media (prefers-reduced-motion: no-preference) {
  .chip.live ha-icon { animation: tag-pulse 1.2s ease-in-out infinite; }
}
@keyframes tag-pulse { 50% { opacity: .35; } }
@container (min-width: 420px) {
  .head .find { width: auto; padding: 0 16px 0 12px; }
  .head .find .label { display: inline; }
}
@container (max-width: 300px) {
  .head > .chip { display: none; }
}
@container (max-width: 260px) {
  .icon { display: none; }
  .foot { padding-left: 0; }
}
`;

// "near hci0" or a MAC means nothing to people: a local adapter is Home Assistant itself.
function receiverLabel(raw) {
  const text = String(raw || "").replace(/\s*\((?:[0-9A-F]{2}[:-]){5}[0-9A-F]{2}\)\s*$/i, "").trim();
  if (!text || /^hci\d+$/i.test(text) || /^(?:[0-9A-F]{2}[:-]){5}[0-9A-F]{2}$/i.test(text) || /^(core ?bluetooth|bluetooth (adapter|scanner))$/i.test(text)) {
    return "Home Assistant";
  }
  return text;
}

// One status line, same words on both tag cards. Returns escaped HTML.
function whereHtml({ away, room, receiver, heard, since }) {
  const r = room ? `<span class="room">${esc(room)}</span>` : "";
  if (away) {
    if (room) return since ? `Last heard in ${r}, ${esc(since)}` : `Last heard in ${r}`;
    return since ? `Out of range since ${esc(since)}` : "Out of range";
  }
  if (room) return `${r}, heard ${esc(heard)}`;
  const h = `Heard ${esc(heard)}`;
  return receiver ? `${h}, near ${esc(receiverLabel(receiver))}` : h;
}

class DewaltTagCard extends HTMLElement {
  static getConfigForm() {
    return {
      schema: [
        { name: "device", required: true, selector: { device: { filter: { integration: DOMAIN } } } },
        { name: "name", selector: { text: {} } },
        { name: "show_temperature", selector: { boolean: {} } },
        {
          name: "layout",
          selector: { select: { mode: "dropdown", options: [{ value: "full", label: "Full" }, { value: "compact", label: "Compact" }] } },
        },
      ],
      computeLabel: (s) =>
        ({ device: "Tag", name: "Name", show_temperature: "Show temperature", layout: "Layout" })[s.name],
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
    this._config = { show_temperature: false, layout: "full", ...config };
    this._note = "";
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  getCardSize() {
    return this._config && this._config.layout === "compact" ? 1 : 2;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6 };
  }

  _state(id) {
    return id && this._hass ? this._hass.states[id] : undefined;
  }

  // Room the tag was last heard in, read once from history while away.
  _lastRoom(entityId, state) {
    if (!entityId || !state || !state.last_changed) return undefined;
    this._rooms = this._rooms || {};
    const key = `${entityId}|${state.last_changed}`;
    if (key in this._rooms) return this._rooms[key];
    this._rooms[key] = undefined;
    const end = new Date(state.last_changed);
    this._hass
      .callWS({
        type: "history/history_during_period",
        start_time: new Date(end.getTime() - 1000).toISOString(),
        end_time: end.toISOString(),
        entity_ids: [entityId],
        include_start_time_state: true,
        significant_changes_only: false,
        minimal_response: false,
        no_attributes: false,
      })
      .then((res) => {
        const rows = (res && res[entityId]) || [];
        const before = rows.find((r) => r.s !== "unavailable" && r.s !== "unknown" && r.a && r.a.room);
        if (before) {
          this._rooms[key] = String(before.a.room);
          this._render();
        }
      })
      .catch(() => {});
    return undefined;
  }

  _moreInfo(entityId) {
    if (!entityId) return;
    this.dispatchEvent(new CustomEvent("hass-more-info", { detail: { entityId }, bubbles: true, composed: true }));
  }

  async _find(id) {
    if (this._busy) return;
    this._busy = true;
    clearTimeout(this._noteTimer);
    this._note = "Connecting to the tag.";
    this._error = false;
    this._render();
    try {
      // No toast: the result shows on the card itself.
      await this._hass.callService("button", "press", { entity_id: id }, undefined, false);
      // The tag acknowledged the writes. Whether it blinks is for you to see.
      this._note = "Asked the tag to blink for 10 seconds, and it acknowledged.";
    } catch (err) {
      this._note = (err && err.message) || "Could not reach the tag.";
      this._error = true;
    }
    this._busy = false;
    this._render();
    this._noteTimer = setTimeout(() => {
      this._note = "";
      this._error = false;
      this._render();
    }, this._error ? ERROR_NOTE_MS : NOTE_MS);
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
    const compact = this._config.layout === "compact";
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
    const room = nearState && nearState.attributes ? nearState.attributes.room : undefined;
    if (!Object.keys(ents).length) {
      mode = "empty";
    } else if (!live(seenState) && !live(nearState)) {
      mode = "away";
      const last = seenState && seenState.last_changed ? new Date(seenState.last_changed) : null;
      if (!last) {
        status = "Not heard yet. Hold its button for 3 seconds to wake it.";
      } else {
        // An unavailable sensor carries no attributes, so ask the history
        // once for the room it was last heard in.
        const lastRoom = this._lastRoom(ents.nearest_scanner, nearState);
        status = whereHtml({ away: true, room: lastRoom, since: when(last, hass) });
      }
    } else {
      if (seen && (now - seen) / 1000 > STALE_SECONDS) mode = "stale";
      status = whereHtml({
        room,
        receiver: live(nearState) ? nearState.state : null,
        heard: seen ? ago(seen, now) : "just now",
      });
    }
    const statusText = status.replace(/<[^>]*>/g, "");

    let body;
    if (mode === "empty") {
      body = `<div class="empty">This tag has no sensors yet. Keep it near a Bluetooth proxy for a minute.</div>`;
    } else {
      const health = live(healthState) ? healthState.state : null;
      const healthCls = health === "critical" ? "bad" : health === "low" ? "warn" : "";
      const healthIcon = health === "critical" ? "mdi:battery-alert-variant-outline" : health === "low" ? "mdi:battery-low" : health === "good" ? "mdi:battery-70" : "mdi:battery-high";
      const chips = [];
      const healthChip = !health ? "" : (`<button class="chip ${healthCls}" data-more="${esc(ents.cell_health)}" aria-label="${esc(HEALTH_WORDS[health] || "Battery")}"><ha-icon icon="${healthIcon}"></ha-icon>${esc(health.charAt(0).toUpperCase() + health.slice(1))}</button>`);
      if (heldState && heldState.state === "on") chips.push(`<button class="chip live" data-more="${esc(ents.button_held)}"><ha-icon icon="mdi:gesture-tap-button"></ha-icon>Button held</button>`);
      if (this._config.show_temperature && live(tempState)) {
        const unit = tempState.attributes.unit_of_measurement || "";
        chips.push(`<button class="chip" data-more="${esc(ents.temperature)}" aria-label="Temperature ${esc(tempState.state)} ${esc(unit)}"><ha-icon icon="mdi:thermometer"></ha-icon>${esc(tempState.state)} ${esc(unit)}</button>`);
      }
      let action = "";
      if (identify) {
        const off = this._busy || mode === "away" || identify.state === "unavailable";
        action = `<button class="find" data-find="${esc(ents.identify)}" ${off ? "disabled" : ""} aria-label="Find it: blink the tag's light"><ha-icon icon="${this._busy ? "mdi:loading" : "mdi:map-marker-radius"}"></ha-icon><span class="label">Find it</span></button>`;
      } else if (commissioned) {
        action = `<button class="setup" data-setup="1"><ha-icon icon="mdi:key-outline"></ha-icon>Add the password to use Find it</button>`;
      }
      // Header: battery chip and Find it, like the strap card. The second
      // row only appears when it has something to say.
      const setup = identify ? "" : action;
      const foot = !compact && (chips.length || setup)
        ? `<div class="foot"><div class="chips">${chips.join("")}${setup}</div></div>`
        : "";
      const headAction = `${compact ? "" : healthChip}${identify ? action : ""}`;
      body = `
        <div class="head">
          <div class="icon" aria-hidden="true"><ha-icon icon="${mode === "away" ? "mdi:tag-off-outline" : "mdi:tag-outline"}"></ha-icon></div>
          <div class="titles">
            <div class="name" title="${esc(name)}">${esc(name)}</div>
            <div class="status" role="status" aria-label="${esc(name)}: ${esc(statusText)}">${status}</div>
          </div>
          ${headAction}
        </div>
        ${foot}
        ${this._note ? `<div class="note ${this._error ? "error" : ""}" aria-live="polite"><ha-icon icon="${this._error ? "mdi:alert-circle-outline" : "mdi:information-outline"}"></ha-icon><span>${esc(this._note)}</span></div>` : ""}`;
    }
    const html = `<style>${STYLE}</style><ha-card class="${mode}${compact ? " compact" : ""}" style="--tag-accent: var(--warning-color, #ffa600)">${body}</ha-card>`;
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
