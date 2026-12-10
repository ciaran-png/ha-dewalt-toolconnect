"""Tests for the Home Assistant independent helpers in models.py."""

from __future__ import annotations

import unittest

import ha_stubs

ha_stubs.install()

from common import (  # noqa: E402
    APPLE,
    BUTTON_HELD_COMMISSIONED,
    BUTTON_HELD_FACTORY,
    CHIP,
    COMMISSIONED,
    IBEACON,
    SBD,
    TAG_MAC,
    UNCOMMISSIONED,
)
from custom_components.dewalt_toolconnect.const import CELL_HEALTH_OPTIONS  # noqa: E402
from custom_components.dewalt_toolconnect.models import (  # noqa: E402
    TagUpdate,
    build_binary_values,
    build_sensor_values,
    cell_health_name,
    decode_manufacturer_data,
    normalize_password,
    tag_title,
)


class TestDecode(unittest.TestCase):
    def test_ibeacon_only_frame_is_ignored(self) -> None:
        self.assertIsNone(decode_manufacturer_data({APPLE: IBEACON}))
        self.assertIsNone(decode_manufacturer_data({}))
        self.assertIsNone(decode_manufacturer_data(None))

    def test_decodes_with_and_without_expected_mac(self) -> None:
        data = {SBD: COMMISSIONED, APPLE: IBEACON}
        adv = decode_manufacturer_data(data)
        assert adv is not None
        self.assertEqual(adv.embedded_mac, TAG_MAC)
        self.assertIsNotNone(decode_manufacturer_data(data, TAG_MAC))
        self.assertIsNotNone(decode_manufacturer_data(data, TAG_MAC.lower()))
        self.assertIsNone(decode_manufacturer_data(data, "00:11:22:33:44:55"))

    def test_too_short_payload(self) -> None:
        self.assertIsNone(decode_manufacturer_data({SBD: b"\xfe\x01"}))


class TestValues(unittest.TestCase):
    def test_cell_health_mapping(self) -> None:
        self.assertEqual([cell_health_name(i) for i in range(4)], CELL_HEALTH_OPTIONS)
        self.assertEqual(CELL_HEALTH_OPTIONS, ["excellent", "good", "low", "critical"])
        self.assertIsNone(cell_health_name(4))
        self.assertIsNone(cell_health_name(None))

    def test_commissioned_sensor_values(self) -> None:
        adv = decode_manufacturer_data({SBD: COMMISSIONED})
        update = TagUpdate(adv, rssi=-71, source="src1", scanner_name="proxy-a")
        self.assertEqual(
            build_sensor_values(update),
            {
                "signal_strength": -71,
                "nearest_scanner": "proxy-a",
                "temperature": 77,
                "coin_cell_raw_voltage": 0xA9,
                "cell_health": "excellent",
            },
        )
        self.assertEqual(
            build_binary_values(update), {"button_held": False, "commissioned": True}
        )

    def test_factory_tag_reports_none_not_missing(self) -> None:
        # Keys are present with None, so stale commissioned values are cleared.
        adv = decode_manufacturer_data({SBD: UNCOMMISSIONED})
        values = build_sensor_values(TagUpdate(adv, None, None, None))
        self.assertEqual(
            values,
            {"temperature": None, "coin_cell_raw_voltage": None, "cell_health": None},
        )
        held = decode_manufacturer_data({SBD: BUTTON_HELD_FACTORY})
        self.assertEqual(
            build_binary_values(TagUpdate(held, None, None, None)),
            {"button_held": True, "commissioned": False},
        )

    def test_uncommissioned_zero_health_byte_is_not_excellent(self) -> None:
        held = decode_manufacturer_data({SBD: BUTTON_HELD_FACTORY})
        self.assertEqual(held.cell_health, 0)
        self.assertIsNone(build_sensor_values(TagUpdate(held, None, None, None))["cell_health"])

    def test_other_models_get_voltage_only(self) -> None:
        chip = decode_manufacturer_data({SBD: CHIP})
        self.assertIsNone(chip.cell_health)
        values = build_sensor_values(TagUpdate(chip, None, None, None))
        self.assertEqual(set(values), {"coin_cell_raw_voltage"})

    def test_stale_update_never_reports_button_held(self) -> None:
        held = decode_manufacturer_data({SBD: BUTTON_HELD_COMMISSIONED})
        self.assertTrue(build_binary_values(TagUpdate(held, None, None, None))["button_held"])
        stale = TagUpdate(held, None, None, None, button_stale=True)
        self.assertEqual(build_binary_values(stale), {"button_held": False, "commissioned": True})

    def test_frame_without_tool_connect_data(self) -> None:
        update = TagUpdate(None, rssi=-80, source="hci0", scanner_name="hci0")
        self.assertEqual(
            build_sensor_values(update),
            {"signal_strength": -80, "nearest_scanner": "hci0"},
        )
        self.assertEqual(build_binary_values(update), {})

    def test_title(self) -> None:
        adv = decode_manufacturer_data({SBD: COMMISSIONED})
        self.assertEqual(tag_title(adv), "DCE041 Tool Connect Tag (Rev 1) BBAA")
        chip = decode_manufacturer_data({SBD: CHIP})
        assert chip is not None
        self.assertEqual(chip.pti_code, "FD0301")


class TestPassword(unittest.TestCase):
    def test_normalizes_case_and_spaces(self) -> None:
        self.assertEqual(normalize_password("  testpw01 "), "TESTPW01")

    def test_rejects_bad_passwords_without_echoing_them(self) -> None:
        for bad in ["", "SHORT", "TESTPW012", "TEST-W01", "TESTPWÄ1", None]:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError) as ctx:
                    normalize_password(bad)  # type: ignore[arg-type]
                if bad:
                    self.assertNotIn(bad.strip().upper(), str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
