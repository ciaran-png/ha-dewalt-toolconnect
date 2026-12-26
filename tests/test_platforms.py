"""Tests for the coordinator, setup and entity platforms, using HA stubs."""

from __future__ import annotations

import types
import unittest
from unittest.mock import MagicMock, patch

import ha_stubs

ha_stubs.install()

from common import (  # noqa: E402
    ADV_ADDRESS,
    APPLE,
    BUTTON_HELD_COMMISSIONED,
    CHIP,
    COMMISSIONED,
    IBEACON,
    OTHER_TAG,
    SBD,
    TAG_MAC,
    TEST_PASSWORD,
    UNCOMMISSIONED,
)
from homeassistant.components import bluetooth  # noqa: E402
from homeassistant.components.bluetooth.passive_update_processor import (  # noqa: E402
    PassiveBluetoothDataUpdate,
    PassiveBluetoothEntityKey,
)

import custom_components.dewalt_toolconnect as integration  # noqa: E402
from custom_components.dewalt_toolconnect import binary_sensor, button, sensor  # noqa: E402
from custom_components.dewalt_toolconnect.coordinator import (  # noqa: E402
    DewaltToolConnectCoordinator,
    process_service_info,
    scanner_display_name,
)
from custom_components.dewalt_toolconnect.models import TagUpdate, decode_manufacturer_data  # noqa: E402


def _entry(**data):
    base = {"address": ADV_ADDRESS, "pti": "FE0201"}
    base.update(data)
    return ha_stubs.ConfigEntry(data=base, unique_id=TAG_MAC, title="Desk tag")


def _info(mfr, rssi=-65, source="SRC-1"):
    return bluetooth.BluetoothServiceInfoBleak(
        address=ADV_ADDRESS, manufacturer_data=mfr, rssi=rssi, source=source
    )


class TestCoordinator(unittest.TestCase):
    def setUp(self) -> None:
        self.hass = ha_stubs.FakeHass()
        scanner = types.SimpleNamespace(name="proxy-b")
        p = patch.object(
            bluetooth,
            "async_scanner_by_source",
            side_effect=lambda hass, src: scanner if src == "SRC-1" else None,
        )
        p.start()
        self.addCleanup(p.stop)

    def test_scanner_name_falls_back_to_source(self) -> None:
        self.assertEqual(scanner_display_name(self.hass, "SRC-1"), "proxy-b")
        self.assertEqual(scanner_display_name(self.hass, "hci0"), "hci0")
        self.assertIsNone(scanner_display_name(self.hass, None))

    def test_process_service_info_decodes_matching_tag(self) -> None:
        update = process_service_info(self.hass, _entry(), _info({SBD: COMMISSIONED, APPLE: IBEACON}))
        assert update.advertisement is not None
        self.assertEqual(update.advertisement.embedded_mac, TAG_MAC)
        self.assertEqual(update.rssi, -65)
        self.assertEqual(update.scanner_name, "proxy-b")
        self.assertEqual(update.device_name, "Desk tag")

    def test_ibeacon_frame_and_foreign_tag_keep_only_radio_fields(self) -> None:
        for mfr in ({APPLE: IBEACON}, {SBD: OTHER_TAG}, {}):
            with self.subTest(mfr=mfr):
                update = process_service_info(self.hass, _entry(), _info(mfr, source="hci0"))
                self.assertIsNone(update.advertisement)
                self.assertEqual(update.scanner_name, "hci0")
                data = sensor.sensor_update_to_bluetooth_data_update(update)
                self.assertIsInstance(data, PassiveBluetoothDataUpdate)
                self.assertEqual(data.devices, {})
                self.assertEqual(
                    set(data.entity_data),
                    {
                        PassiveBluetoothEntityKey("signal_strength", None),
                        PassiveBluetoothEntityKey("nearest_scanner", None),
                        PassiveBluetoothEntityKey("last_seen", None),
                    },
                )
                self.assertEqual(
                    binary_sensor.binary_update_to_bluetooth_data_update(update).entity_data, {}
                )

    def test_coordinator_is_passive_and_not_connectable(self) -> None:
        coord = DewaltToolConnectCoordinator(self.hass, MagicMock(), ADV_ADDRESS, lambda s: s)
        self.assertEqual(coord.address, ADV_ADDRESS)
        self.assertFalse(coord.connectable)
        self.assertIs(coord.mode, bluetooth.BluetoothScanningMode.PASSIVE)

    def test_refresh_from_cache_pushes_latest_service_info(self) -> None:
        entry = _entry()
        updates = []
        coord = DewaltToolConnectCoordinator(
            self.hass, MagicMock(), ADV_ADDRESS, lambda s: process_service_info(self.hass, entry, s)
        )
        coord.async_set_updated_data = updates.append  # type: ignore[method-assign]
        with patch.object(bluetooth, "async_last_service_info", return_value=None) as last:
            coord.async_refresh_from_cache()
            last.assert_called_once_with(self.hass, ADV_ADDRESS, connectable=False)
        self.assertEqual(updates, [])
        with patch.object(
            bluetooth, "async_last_service_info", return_value=_info({SBD: COMMISSIONED}, rssi=-90)
        ):
            coord.async_refresh_from_cache()
        self.assertEqual(updates[0].rssi, -90)

    def test_refresh_from_old_cached_hold_reads_button_off(self) -> None:
        entry = _entry()
        updates = []
        coord = DewaltToolConnectCoordinator(
            self.hass, MagicMock(), ADV_ADDRESS, lambda s: process_service_info(self.hass, entry, s)
        )
        coord.async_set_updated_data = updates.append  # type: ignore[method-assign]
        held = _info({SBD: BUTTON_HELD_COMMISSIONED})
        held.time = 1000.0
        with (
            patch.object(bluetooth, "async_last_service_info", return_value=held),
            patch.object(bluetooth, "MONOTONIC_TIME", return_value=1005.0),
        ):
            coord.async_refresh_from_cache()
        with (
            patch.object(bluetooth, "async_last_service_info", return_value=held),
            patch.object(bluetooth, "MONOTONIC_TIME", return_value=1030.0),
        ):
            coord.async_refresh_from_cache()
        fresh, old = (binary_sensor.build_binary_values(u) for u in updates)
        self.assertTrue(fresh["button_held"])
        self.assertFalse(old["button_held"])
        self.assertTrue(old["commissioned"])

    def test_old_hold_replayed_on_start_reads_button_off(self) -> None:
        # Home Assistant hands a new listener its cached advert at once, so
        # the age rule is part of the update method and not only of the refresh.
        coord = DewaltToolConnectCoordinator(
            self.hass, MagicMock(), ADV_ADDRESS, lambda s: process_service_info(self.hass, _entry(), s)
        )
        held = _info({SBD: BUTTON_HELD_COMMISSIONED})
        held.time = 1000.0
        for now, expected in ((1005.0, True), (1150.0, False)):
            with self.subTest(age=now - held.time), patch.object(
                bluetooth, "MONOTONIC_TIME", return_value=now
            ):
                values = binary_sensor.build_binary_values(coord._update_method(held))
                self.assertIs(values["button_held"], expected)
                self.assertTrue(values["commissioned"])

    def test_unpair_clears_values_and_ibeacon_frame_keeps_them(self) -> None:
        entry = _entry()
        coord = DewaltToolConnectCoordinator(
            self.hass, MagicMock(), ADV_ADDRESS, lambda s: process_service_info(self.hass, entry, s)
        )
        proc = sensor.PassiveBluetoothDataProcessor(sensor.sensor_update_to_bluetooth_data_update)
        coord.async_register_processor(proc)
        key = lambda k: PassiveBluetoothEntityKey(k, None)  # noqa: E731
        coord.async_set_updated_data(coord._update_method(_info({SBD: COMMISSIONED})))
        coord.async_set_updated_data(coord._update_method(_info({APPLE: IBEACON})))
        # The interleaved iBeacon frame must not blank the readings.
        self.assertEqual(proc.entity_data[key("temperature")], 77)
        coord.async_set_updated_data(coord._update_method(_info({SBD: UNCOMMISSIONED})))
        for name in ("temperature", "coin_cell_raw_voltage", "cell_health"):
            self.assertIsNone(proc.entity_data[key(name)], name)


class TestSensorMapping(unittest.TestCase):
    def test_commissioned_update_to_entities(self) -> None:
        adv = decode_manufacturer_data({SBD: COMMISSIONED})
        update = TagUpdate(adv, rssi=-60, source="SRC-1", scanner_name="proxy-a", device_name="Desk tag")
        data = sensor.sensor_update_to_bluetooth_data_update(update)
        key = lambda k: PassiveBluetoothEntityKey(k, None)  # noqa: E731
        self.assertEqual(data.entity_data[key("temperature")], 77)
        self.assertEqual(data.entity_data[key("coin_cell_raw_voltage")], 0xA9)
        self.assertEqual(data.entity_data[key("cell_health")], "excellent")
        self.assertEqual(data.entity_data[key("signal_strength")], -60)
        self.assertEqual(data.entity_data[key("nearest_scanner")], "proxy-a")
        self.assertEqual(set(data.entity_names.values()), {None})
        temp = data.entity_descriptions[key("temperature")]
        self.assertEqual(temp.native_unit_of_measurement, "°F")
        self.assertEqual(temp.device_class, "temperature")
        volt = data.entity_descriptions[key("coin_cell_raw_voltage")]
        self.assertIsNone(volt.native_unit_of_measurement)
        self.assertIsNone(volt.device_class)
        self.assertEqual(volt.entity_category, "diagnostic")
        health = data.entity_descriptions[key("cell_health")]
        self.assertEqual(health.device_class, "enum")
        self.assertEqual(health.options, ["excellent", "good", "low", "critical"])
        device = data.devices[None]
        self.assertEqual(device.name, "Desk tag")
        self.assertEqual(device.manufacturer, "DEWALT")
        self.assertEqual(device.model_id, "FE0201")

        bdata = binary_sensor.binary_update_to_bluetooth_data_update(update)
        self.assertEqual(bdata.entity_data[key("commissioned")], True)
        self.assertEqual(bdata.entity_data[key("button_held")], False)
        self.assertEqual(bdata.entity_descriptions[key("commissioned")].entity_category, "diagnostic")
        self.assertIsNone(bdata.entity_descriptions[key("button_held")].entity_category)


    def test_restored_description_keeps_its_enums(self) -> None:
        # Home Assistant stores descriptions as text. It converts the
        # temperature only when the device class is the enum member itself.
        restored = sensor.SensorEntityDescription(
            key="temperature", device_class="temperature", native_unit_of_measurement="°F"
        )
        entity = sensor.DewaltToolConnectSensorEntity(
            MagicMock(), PassiveBluetoothEntityKey("temperature", None), restored
        )
        self.assertIs(
            entity.entity_description.device_class,
            sensor.SENSOR_DESCRIPTIONS["temperature"].device_class,
        )


class TestSetup(unittest.IsolatedAsyncioTestCase):
    async def test_setup_entry_wires_coordinator_and_platforms(self) -> None:
        hass = ha_stubs.FakeHass()
        entry = _entry()
        await integration.async_setup_entry(hass, entry)
        coord = entry.runtime_data
        self.assertIsInstance(coord, DewaltToolConnectCoordinator)
        self.assertEqual(coord.address, ADV_ADDRESS)
        self.assertTrue(coord.started)
        self.assertEqual(
            sorted(str(p) for p in hass.config_entries.forwarded[0][1]),
            ["binary_sensor", "button", "sensor"],
        )
        self.assertEqual(len(hass.tracked_intervals), 1)
        self.assertEqual(hass.tracked_intervals[0][1].total_seconds(), 30)
        # Start, cache refresh, and the two registry listeners for the room.
        self.assertEqual(len(entry.unload_callbacks), 4)

        # Platforms register processors, then data flows to entities.
        added = []
        await sensor.async_setup_entry(hass, entry, added.extend)
        await binary_sensor.async_setup_entry(hass, entry, added.extend)
        self.assertEqual(len(coord._processors), 2)
        with patch.object(bluetooth, "async_scanner_by_source", return_value=None):
            coord.async_set_updated_data(coord._update_method(_info({SBD: COMMISSIONED})))
        sproc, bproc = coord._processors
        ent = sproc.entity_class(sproc, PassiveBluetoothEntityKey("temperature", None), None)
        self.assertEqual(ent.native_value, 77)
        bent = bproc.entity_class(bproc, PassiveBluetoothEntityKey("commissioned", None), None)
        self.assertTrue(bent.is_on)

        await integration.async_unload_entry(hass, entry)
        self.assertEqual(hass.config_entries.forwarded, [])

    async def test_identify_button_only_for_verified_pti_with_password(self) -> None:
        hass = ha_stubs.FakeHass()
        added = []
        # Passive-only entries store no password and get no button.
        await button.async_setup_entry(hass, _entry(), added.extend)
        self.assertEqual(added, [])
        await button.async_setup_entry(hass, _entry(password=TEST_PASSWORD), added.extend)
        self.assertEqual(len(added), 1)
        btn = added[0]
        self.assertEqual(btn._attr_unique_id, f"{ADV_ADDRESS}-identify")
        self.assertEqual(btn._attr_device_info.connections, {("bluetooth", ADV_ADDRESS)})
        self.assertEqual(btn.entity_description.device_class, "identify")

        added.clear()
        await button.async_setup_entry(
            hass, _entry(pti="FD0301", password=TEST_PASSWORD), added.extend
        )
        self.assertEqual(added, [])
        self.assertEqual(decode_manufacturer_data({SBD: CHIP}).pti_code, "FD0301")


if __name__ == "__main__":
    unittest.main()
