"""The area of the proxy that heard a new tag is offered for its device."""

from __future__ import annotations

import types
import unittest

import ha_stubs

ha_stubs.install()

from common import COMMISSIONED, SBD  # noqa: E402

from custom_components.dewalt_toolconnect.coordinator import scanner_area_name  # noqa: E402
from custom_components.dewalt_toolconnect.entity import device_info_for_update  # noqa: E402
from custom_components.dewalt_toolconnect.models import TagUpdate  # noqa: E402
from custom_components.dewalt_toolconnect.parser import decode_manufacturer_payload  # noqa: E402

PROXY = "AA:AA:AA:00:00:FA"


class TestSuggestedArea(unittest.TestCase):
    def test_proxy_area_is_suggested(self) -> None:
        hass = ha_stubs.FakeHass()
        hass.device_registry.devices[("mac", PROXY.lower())] = types.SimpleNamespace(area_id="a1")
        hass.area_registry.areas["a1"] = types.SimpleNamespace(name="Garage")
        self.assertEqual(scanner_area_name(hass, PROXY), "Garage")

    def test_no_area_or_no_source(self) -> None:
        hass = ha_stubs.FakeHass()
        self.assertIsNone(scanner_area_name(hass, PROXY))
        self.assertIsNone(scanner_area_name(hass, None))
        hass.device_registry.devices[("mac", PROXY.lower())] = types.SimpleNamespace(area_id=None)
        self.assertIsNone(scanner_area_name(hass, PROXY))

    def test_device_info_carries_it(self) -> None:
        adv = decode_manufacturer_payload(SBD, COMMISSIONED)
        update = TagUpdate(adv, -60, PROXY, "proxy", suggested_area="Garage")
        self.assertEqual(device_info_for_update(update)[None].suggested_area, "Garage")
        update = TagUpdate(adv, -60, PROXY, "proxy")
        self.assertIsNone(device_info_for_update(update)[None].suggested_area)


if __name__ == "__main__":
    unittest.main()


class TestLastSeenRestore(unittest.TestCase):
    def test_restored_text_becomes_a_time(self) -> None:
        import datetime

        from custom_components.dewalt_toolconnect import sensor

        entity = sensor.DewaltToolConnectSensorEntity.__new__(sensor.DewaltToolConnectSensorEntity)
        entity.entity_description = sensor.SENSOR_DESCRIPTIONS["last_seen"]
        entity.entity_key = "k"
        entity.processor = types.SimpleNamespace(entity_data={"k": "2026-01-01T10:00:00+00:00"})
        self.assertEqual(
            entity.native_value, datetime.datetime(2026, 1, 1, 10, tzinfo=datetime.UTC)
        )
