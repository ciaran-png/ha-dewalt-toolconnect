"""Static checks: translations, manifest and HACS metadata stay consistent."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

import ha_stubs

ha_stubs.install()

from custom_components.dewalt_toolconnect import binary_sensor, button, config_flow, sensor  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "custom_components" / "dewalt_toolconnect"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class TestStrings(unittest.TestCase):
    def setUp(self) -> None:
        self.strings = _load(PKG / "strings.json")

    def test_english_translation_matches_strings(self) -> None:
        self.assertEqual(self.strings, _load(PKG / "translations" / "en.json"))

    def test_entity_translation_keys_exist(self) -> None:
        entity = self.strings["entity"]
        for platform, descriptions in (
            ("sensor", sensor.SENSOR_DESCRIPTIONS.values()),
            ("binary_sensor", binary_sensor.BINARY_SENSOR_DESCRIPTIONS.values()),
        ):
            for desc in descriptions:
                if desc.translation_key:
                    self.assertIn(desc.translation_key, entity[platform], desc.key)
                else:
                    # Unnamed entities must take their name from a device class.
                    self.assertIsNotNone(desc.device_class, desc.key)
        states = entity["sensor"]["cell_health"]["state"]
        self.assertEqual(list(states), sensor.SENSOR_DESCRIPTIONS["cell_health"].options)

    def test_exception_keys_exist(self) -> None:
        used = set(re.findall(r'translation_key="([a-z_]+)"', Path(button.__file__).read_text()))
        self.assertTrue(used)
        self.assertEqual(used, set(self.strings["exceptions"]))

    def test_flow_keys_exist(self) -> None:
        source = Path(config_flow.__file__).read_text()
        config = self.strings["config"]
        errors = set(re.findall(r'errors\[[^\]]+\] = "([a-z_]+)"', source))
        self.assertTrue(errors <= set(config["error"]), errors - set(config["error"]))
        # Commissioning failures show on a menu, as a plain reason line.
        failures = set(re.findall(r'return "([a-z_]+)"', source))
        self.assertTrue(failures <= set(config_flow.FAILURE_REASONS), failures)
        aborts = set(re.findall(r'reason="([a-z_]+)"', source)) | {
            "already_configured",
            config_flow.ABORT_ALREADY_COMMISSIONED,
        }
        for key in re.findall(r'description="([a-z_]+)"', source):
            self.assertIn(key, config["create_entry"])
        self.assertIn("{password}", config["create_entry"]["commissioned"])
        self.assertEqual(
            set(re.findall(r'progress_action="([a-z_]+)"', source)), set(config["progress"])
        )
        known = set(config["abort"]) | set(self.strings["options"]["abort"])
        self.assertTrue(aborts <= known, aborts - known)
        for step in re.findall(r'(?<!next_)step_id="([a-z_]+)"', source):
            if step in self.strings["options"]["step"]:
                pass
            else:
                self.assertIn(step, config["step"])
        menu = set(config["step"]["setup"]["menu_options"])
        menu |= set(config["step"]["setup_new"]["menu_options"])
        self.assertEqual(
            menu,
            {config_flow.MENU_PASSWORD, config_flow.MENU_COMMISSION, config_flow.MENU_PASSIVE_ONLY},
        )
        for option in menu:
            self.assertTrue(hasattr(config_flow.DewaltToolConnectConfigFlow, f"async_step_{option}"))


class TestManifest(unittest.TestCase):
    def test_manifest(self) -> None:
        manifest = _load(PKG / "manifest.json")
        self.assertEqual(manifest["domain"], "dewalt_toolconnect")
        self.assertTrue(manifest["config_flow"])
        self.assertEqual(manifest["integration_type"], "device")
        self.assertIn("version", manifest)
        # 4.6.0 is the first bleak-retry-connector with establish_connection(pair=).
        self.assertEqual(manifest["requirements"], ["bleak-retry-connector>=4.6.0"])
        self.assertEqual(manifest["documentation"], "https://github.com/ciaran-png/ha-dewalt-toolconnect")
        self.assertEqual(
            manifest["issue_tracker"], "https://github.com/ciaran-png/ha-dewalt-toolconnect/issues"
        )
        matchers = manifest["bluetooth"]
        self.assertIn({"connectable": False, "manufacturer_id": 254}, matchers)
        self.assertIn(
            {"connectable": False, "service_uuid": "0000face-0000-1000-8000-00805f9b34fb"},
            matchers,
        )
        keys = list(manifest)
        self.assertEqual(keys[:2], ["domain", "name"])
        self.assertEqual(keys[2:], sorted(keys[2:]))

    def test_hacs(self) -> None:
        hacs = _load(ROOT / "hacs.json")
        self.assertEqual(hacs["name"], "DEWALT Tool Connect")
        self.assertIn("homeassistant", hacs)
        self.assertLessEqual(set(hacs), {"name", "homeassistant", "render_readme", "hacs", "country", "zip_release", "filename", "content_in_root", "hide_default_branch", "persistent_directory"})
        self.assertTrue((ROOT / "LICENSE").is_file())


if __name__ == "__main__":
    unittest.main()


class TestCardStrings(unittest.TestCase):
    def test_every_done_screen_has_card_variants(self) -> None:
        strings = _load(PKG / "strings.json")
        done = strings["config"]["create_entry"]
        for base in ("commissioned", "commissioned_unconfirmed", "ready", "ready_passive"):
            self.assertIn("Community", done[base])
            self.assertIn("By card", done[base])
            self.assertIn("{dashboard}", done[f"{base}_card"])
            self.assertIn("{dashboard}", done[f"{base}_card_failed"])
        for variant in ("", "_card", "_card_failed"):
            for base in ("commissioned", "commissioned_unconfirmed"):
                self.assertIn("{password}", done[base + variant])
                self.assertIn("Commissioned sensor", done[base + variant])
                # Acknowledged writes are not the tag saying it is set up.
                self.assertNotIn("{name} is set up", done[base + variant])
            self.assertNotIn("accepted", done["commissioned_unconfirmed" + variant])
        self.assertEqual(strings["selector"]["add_card"]["options"]["not_now"], "Not now")
        step = strings["config"]["step"]["add_card"]
        self.assertTrue(step["data_description"]["dashboard"])
