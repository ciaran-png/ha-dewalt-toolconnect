"""Optional smoke test against a real Home Assistant install.

The other tests use the stand-ins in ha_stubs.py, which cannot catch a
mismatch with real Home Assistant. Set DEWALT_HA_PYTHON to a Python that has
homeassistant installed (for example a 2026.11 venv) to run this check. It
imports every module and builds the flow schemas in a fresh interpreter.
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]

SCRIPT = """
import importlib, inspect, sys
sys.path.insert(0, sys.argv[1])
pkg = "custom_components.dewalt_toolconnect"
for name in ("", ".config_flow", ".coordinator", ".sensor", ".binary_sensor", ".button"):
    importlib.import_module(pkg + name)
from custom_components.dewalt_toolconnect import config_flow
from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntries, ConfigFlow
for attr in ("MONOTONIC_TIME", "async_last_service_info", "async_process_advertisements",
             "async_ble_device_from_address", "async_discovered_service_info",
             "async_scanner_by_source", "BluetoothCallbackMatcher"):
    assert hasattr(bluetooth, attr), attr
params = inspect.signature(ConfigFlow.async_create_entry).parameters
assert "description" in params and "description_placeholders" in params
assert hasattr(ConfigEntries, "async_schedule_reload")
vol = config_flow.vol
vol.Schema({vol.Required("password"): config_flow.PASSWORD_SELECTOR})({"password": "TESTPW01"})
vol.Schema({vol.Required("address"): vol.In({"AA": "x"})})({"address": "AA"})
print("real-ha-ok")
"""


@unittest.skipUnless(os.environ.get("DEWALT_HA_PYTHON"), "DEWALT_HA_PYTHON is not set")
class TestRealHomeAssistant(unittest.TestCase):
    def test_imports_and_schemas(self) -> None:
        result = subprocess.run(
            [os.environ["DEWALT_HA_PYTHON"], "-c", SCRIPT, str(ROOT)],
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
        self.assertIn("real-ha-ok", result.stdout)


if __name__ == "__main__":
    unittest.main()
