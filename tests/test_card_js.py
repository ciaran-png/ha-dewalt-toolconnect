"""Runs the dashboard card in node against a small stand-in for the browser.

Skipped when node is not installed.
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / "custom_components" / "dewalt_toolconnect" / "frontend" / "dewalt-tag-card.js"

SCRIPT = """
const fs = require("fs");
const RealDate = Date;
let now = new RealDate(2026, 0, 15, 12, 0).getTime();
globalThis.Date = class extends RealDate {
  constructor(...a) { a.length ? super(...a) : super(now); }
  static now() { return now; }
};
let timers = [];
let nextId = 1;
globalThis.setTimeout = (run, ms) => { timers.push({ id: nextId, at: now + ms, run }); return nextId++; };
globalThis.clearTimeout = (id) => { timers = timers.filter((t) => t.id !== id); };
function pass(ms) {
  now += ms;
  const due = timers.filter((t) => t.at <= now);
  timers = timers.filter((t) => t.at > now);
  due.forEach((t) => t.run());
}
globalThis.HTMLElement = class {
  attachShadow() { this.shadowRoot = { innerHTML: "", addEventListener() {} }; }
  dispatchEvent() {}
};
const cards = {};
globalThis.customElements = { get: (k) => cards[k], define: (k, v) => { cards[k] = v; } };
globalThis.window = globalThis;
(0, eval)(fs.readFileSync(process.argv[1], "utf8"));

const entity = (id, key) => ({ entity_id: id, device_id: "d", platform: "dewalt_toolconnect", translation_key: key });
const hass = (states, press = async () => {}) => ({
  locale: { language: "en-US" },
  devices: { d: { name: "Tag" } },
  entities: {
    a: entity("sensor.last_seen", "last_seen"),
    b: entity("sensor.nearest_scanner", "nearest_scanner"),
    c: entity("button.identify"),
  },
  states,
  callService: press,
  callWS: async () => ({}),
});
const live = () => ({
  "sensor.last_seen": { state: new Date().toISOString(), attributes: {} },
  "sensor.nearest_scanner": { state: "Proxy", attributes: { room: "Garage" } },
  "button.identify": { state: "unknown", attributes: {} },
});
function card(h) {
  const c = new cards["dewalt-tag-card"]();
  c.setConfig({ device: "d" });
  c.hass = h;
  return c;
}
const note = (c) => (c.shadowRoot.innerHTML.match(/class="note[^>]*>.*?<span>([^<]*)/) || [])[1] || "";
const status = (c) => c.shadowRoot.innerHTML.match(/class="status"[^>]*>([^<]*)/)[1];
const away = (since) => {
  const gone = { state: "unavailable", attributes: {}, last_changed: since.toISOString() };
  return status(card(hass({ "sensor.last_seen": gone, "sensor.nearest_scanner": gone })));
};

(async () => {
  const out = {};
  const ok = card(hass(live()));
  await ok._find("button.identify");
  out.pressed = note(ok);
  pass(9000);
  out.after9 = note(ok);
  // A second press starts its own countdown.
  await ok._find("button.identify");
  pass(5000);
  out.secondAfter5 = note(ok);
  pass(5000);
  out.secondAfter10 = note(ok);

  const failing = card(hass(live(), async () => { throw new Error("No luck."); }));
  await failing._find("button.identify");
  pass(20000);
  out.errorAfter20 = note(failing);
  pass(10000);
  out.errorAfter30 = note(failing);

  out.awayToday = away(new Date(2026, 0, 15, 0, 44));
  out.awayEarlier = away(new Date(2026, 0, 12, 0, 44));
  console.log(JSON.stringify(out));
})();
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TestCardInNode(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        result = subprocess.run(
            ["node", "-e", SCRIPT, str(CARD)], capture_output=True, text=True, timeout=60
        )
        if result.returncode:
            raise AssertionError(result.stderr[-2000:])
        cls.out = json.loads(result.stdout)

    def test_find_it_says_what_is_known(self) -> None:
        # The card knows the tag acknowledged the request, not that it blinks.
        self.assertEqual(
            self.out["pressed"], "Asked the tag to blink for 10 seconds, and it acknowledged."
        )

    def test_result_goes_away(self) -> None:
        self.assertTrue(self.out["after9"])
        self.assertTrue(self.out["secondAfter5"])
        self.assertEqual(self.out["secondAfter10"], "")
        self.assertEqual(self.out["errorAfter20"], "No luck.")
        self.assertEqual(self.out["errorAfter30"], "")

    def test_away_time_has_its_date_unless_today(self) -> None:
        self.assertIn("12:44", self.out["awayToday"])
        self.assertNotIn("Jan", self.out["awayToday"])
        self.assertIn("Jan 12", self.out["awayEarlier"])
        self.assertIn("12:44", self.out["awayEarlier"])


if __name__ == "__main__":
    unittest.main()
