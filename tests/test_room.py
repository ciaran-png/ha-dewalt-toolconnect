"""The receiver sensor names the room of the adapter or proxy that heard the tag."""

from __future__ import annotations

import types
import unittest

import ha_stubs

ha_stubs.install()

from custom_components.dewalt_toolconnect import sensor  # noqa: E402
from custom_components.dewalt_toolconnect.coordinator import (  # noqa: E402
    DewaltToolConnectCoordinator,
    scanner_area_name,
    scanner_room_name,
)
from custom_components.dewalt_toolconnect.models import TagUpdate  # noqa: E402

BLE = "AA:AA:AA:00:00:FA"
WIFI = "aa:aa:aa:00:00:f8"


def _device(area_id=None, via=None, entries=()):
    return types.SimpleNamespace(area_id=area_id, via_device_id=via, config_entries=set(entries))


def _house():
    """A proxy as the owner's registry has it: ESPHome device plus bluetooth device."""
    hass = ha_stubs.FakeHass()
    esphome = _device(area_id=None)
    hass.device_registry.by_id["esp"] = esphome
    hass.device_registry.devices[("mac", WIFI)] = esphome
    bt = _device(area_id=None, via="esp")
    hass.device_registry.devices[("bluetooth", BLE)] = bt
    hass.area_registry.areas["bath"] = types.SimpleNamespace(name="Bathroom")
    return hass, esphome, bt


class TestRoomLookup(unittest.TestCase):
    def test_area_on_bluetooth_device(self) -> None:
        hass, _esp, bt = _house()
        bt.area_id = "bath"
        self.assertEqual(scanner_room_name(hass, BLE), "Bathroom")
        self.assertEqual(scanner_room_name(hass, BLE.lower()), "Bathroom")

    def test_area_only_on_parent_device(self) -> None:
        hass, esp, _bt = _house()
        esp.area_id = "bath"
        self.assertEqual(scanner_room_name(hass, BLE), "Bathroom")

    def test_area_on_both_prefers_the_receiver(self) -> None:
        hass, esp, bt = _house()
        hass.area_registry.areas["kit"] = types.SimpleNamespace(name="Kitchen")
        esp.area_id = "kit"
        bt.area_id = "bath"
        self.assertEqual(scanner_room_name(hass, BLE), "Bathroom")

    def test_no_area(self) -> None:
        hass, _esp, _bt = _house()
        self.assertIsNone(scanner_room_name(hass, BLE))
        self.assertIsNone(scanner_room_name(hass, None))
        self.assertIsNone(scanner_room_name(hass, "hci0"))

    def test_area_renamed_and_moved_show_at_once(self) -> None:
        hass, _esp, bt = _house()
        bt.area_id = "bath"
        hass.area_registry.areas["bath"].name = "Main bath"
        self.assertEqual(scanner_room_name(hass, BLE), "Main bath")
        hass.area_registry.areas["bed"] = types.SimpleNamespace(name="Bedroom")
        bt.area_id = "bed"
        self.assertEqual(scanner_room_name(hass, BLE), "Bedroom")

    def test_suggested_area_unchanged(self) -> None:
        # The parent lookup is for the room only; suggested_area keeps its old rule.
        hass, esp, _bt = _house()
        esp.area_id = "bath"
        self.assertIsNone(scanner_area_name(hass, BLE))


def _coordinator(rooms):
    calls = iter(rooms)

    def update_method(_info):
        room = next(calls)
        return TagUpdate(None, -60, BLE if room != "none" else None, "proxy", room=None if room in ("none", "noarea") else room)

    coord = DewaltToolConnectCoordinator(ha_stubs.FakeHass(), None, address="AA:BB", update_method=update_method)
    return coord


class TestRoomAttribute(unittest.TestCase):
    def _entity(self, coord, key="nearest_scanner"):
        entity = sensor.DewaltToolConnectSensorEntity.__new__(sensor.DewaltToolConnectSensorEntity)
        entity.entity_description = sensor.SENSOR_DESCRIPTIONS[key]
        entity.processor = types.SimpleNamespace(coordinator=coord, entity_data={})
        return entity

    def test_attribute_follows_the_room_and_writes_only_on_change(self) -> None:
        coord = _coordinator(["Bedroom", "Bedroom", "Bedroom", "Kitchen", "noarea", "none"])
        writes = []
        coord.async_add_room_listener(lambda: writes.append(coord.last_room))
        entity = self._entity(coord)
        for _ in range(3):
            coord._update_method(None)
            coord._async_notify_room()
        self.assertEqual(entity.extra_state_attributes, {"room": "Bedroom"})
        self.assertEqual(writes, ["Bedroom"])  # one write for three adverts
        coord._update_method(None)
        coord._async_notify_room()
        self.assertEqual(entity.extra_state_attributes, {"room": "Kitchen"})
        coord._update_method(None)  # a receiver with no area: the attribute goes away
        coord._async_notify_room()
        self.assertIsNone(entity.extra_state_attributes)
        coord._update_method(None)  # no source at all: keep what we had
        coord._async_notify_room()
        self.assertEqual(writes, ["Bedroom", "Kitchen", None])

    def test_restored_sensor_without_room(self) -> None:
        coord = _coordinator([])
        self.assertIsNone(self._entity(coord).extra_state_attributes)
        entity = self._entity(None)
        entity.processor = types.SimpleNamespace(entity_data={})  # no coordinator yet
        self.assertIsNone(entity.extra_state_attributes)

    def test_other_sensors_have_no_room(self) -> None:
        coord = _coordinator(["Bedroom"])
        coord._update_method(None)
        self.assertIsNone(self._entity(coord, "last_seen").extra_state_attributes)


if __name__ == "__main__":
    unittest.main()
