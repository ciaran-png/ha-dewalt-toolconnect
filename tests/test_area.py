"""The area of the proxy that heard a new tag is offered for its device."""

from __future__ import annotations

import types
import unittest

import ha_stubs

ha_stubs.install()

from common import COMMISSIONED, SBD

from custom_components.dewalt_toolconnect.coordinator import scanner_area_name
from custom_components.dewalt_toolconnect.entity import device_info_for_update
from custom_components.dewalt_toolconnect.models import TagUpdate
from custom_components.dewalt_toolconnect.parser import decode_manufacturer_payload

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
