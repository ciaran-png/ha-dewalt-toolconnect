"""Unit tests for DEWALT Tool Connect BLE advertisement parser and GATT encoders."""

from __future__ import annotations

import unittest
import uuid
from unittest.mock import AsyncMock, MagicMock

import ha_stubs

ha_stubs.install()

from custom_components.dewalt_toolconnect.gatt import (
    commission_tag_rev1,
    encode_identify_duration,
    generate_owner_password,
    identify_tag_rev1,
    read_commissioned_rev1,
    unpair_tag_rev1,
    validate_owner_password,
)
from custom_components.dewalt_toolconnect.parser import (
    REV1_AUTH_PASSWORD_UUID,
    REV1_BEACON_CONTROL_UUID,
    REV1_BEACON_UUID,
    REV1_COMMISSION_UUID,
    REV1_FIRST_PAIRING_DATE_UUID,
    REV1_PAIRING_CONTROL_UUID,
    REV1_TAG_IDENTIFY_CHAR_UUID,
    SBD_COMPANY_ID,
    decode_manufacturer_payload,
)


class TestToolConnectParser(unittest.TestCase):
    def test_rev1_uncommissioned_idle(self) -> None:
        # Synthetic MAC FE:EE:DD:CC:BB:AA -> little-endian aa bb cc dd ee fe
        payload = bytes.fromhex("feaabbccddeefe01020000000000000000000000")
        adv = decode_manufacturer_payload(SBD_COMPANY_ID, payload)
        assert adv is not None
        self.assertEqual(adv.pti_code, "FE0201")
        self.assertEqual(adv.embedded_mac, "FE:EE:DD:CC:BB:AA")
        self.assertFalse(adv.is_button_pressed)
        self.assertFalse(adv.is_commissioned)
        self.assertFalse(adv.is_pairing_mode)
        self.assertIsNone(adv.raw_voltage_byte)
        self.assertIsNone(adv.raw_temperature_byte)

    def test_rev1_uncommissioned_button_held(self) -> None:
        payload = bytes.fromhex("feaabbccddeefe01024000000000000000000000")
        adv = decode_manufacturer_payload(SBD_COMPANY_ID, payload)
        assert adv is not None
        self.assertTrue(adv.is_button_pressed)
        self.assertTrue(adv.is_pairing_mode)
        self.assertFalse(adv.is_commissioned)

    def test_rev1_commissioned_telemetry(self) -> None:
        payload = bytes.fromhex("feaabbccddeefe0102800000a900000000017514")
        adv = decode_manufacturer_payload(SBD_COMPANY_ID, payload)
        assert adv is not None
        self.assertEqual(adv.pti_code, "FE0201")
        self.assertEqual(adv.embedded_mac, "FE:EE:DD:CC:BB:AA")
        self.assertTrue(adv.is_commissioned)
        self.assertFalse(adv.is_button_pressed)
        self.assertEqual(adv.cell_health, 0)
        self.assertEqual(adv.raw_voltage_byte, 0xA9)
        self.assertEqual(adv.raw_temperature_byte, 0x75)
        self.assertEqual(adv.temperature_f_approx, 77)

    def test_accepts_full_amfd_with_company_id_prefix(self) -> None:
        amfd = bytes.fromhex("fe00feaabbccddeefe0102810000a800000000017414")
        adv = decode_manufacturer_payload(SBD_COMPANY_ID, amfd)
        assert adv is not None
        self.assertEqual(adv.pti_code, "FE0201")
        self.assertEqual(adv.embedded_mac, "FE:EE:DD:CC:BB:AA")
        self.assertTrue(adv.is_commissioned)
        self.assertEqual(adv.raw_voltage_byte, 0xA8)
        self.assertEqual(adv.temperature_f_approx, 76)


class TestToolConnectGatt(unittest.IsolatedAsyncioTestCase):
    def test_password_and_duration_validation(self) -> None:
        pwd = generate_owner_password()
        self.assertEqual(len(validate_owner_password(pwd)), 8)
        self.assertEqual(encode_identify_duration(10), b"\x0a\x00")
        with self.assertRaises(ValueError):
            validate_owner_password("short")
        with self.assertRaises(ValueError):
            encode_identify_duration(0)

    async def test_commission_identify_unpair_sequences(self) -> None:
        client = MagicMock()
        client.write_gatt_char = AsyncMock()
        client.read_gatt_char = AsyncMock(return_value=b"\x00\x00\x00\x00")
        char = MagicMock()
        char.uuid = REV1_TAG_IDENTIFY_CHAR_UUID
        svc = MagicMock()
        svc.characteristics = [char]
        client.services = [svc]

        b_uuid = uuid.UUID("11111111-2222-3333-4444-555555555555")
        await commission_tag_rev1(client, "TEST1234", beacon_uuid=b_uuid, epoch_seconds=1700000000)
        writes = [(c.args[0], c.args[1]) for c in client.write_gatt_char.call_args_list]
        self.assertEqual(
            writes,
            [
                (REV1_AUTH_PASSWORD_UUID, b"TEST1234"),
                (REV1_FIRST_PAIRING_DATE_UUID, b"\x00\xf1\x53\x65"),
                (REV1_BEACON_UUID, b_uuid.bytes),
                (REV1_BEACON_CONTROL_UUID, b"\x01\xff\x01"),
                (REV1_COMMISSION_UUID, b"\x01"),
            ],
        )

        client.write_gatt_char.reset_mock()
        await identify_tag_rev1(client, "TEST1234", seconds=10)
        self.assertEqual(
            [(c.args[0], c.args[1]) for c in client.write_gatt_char.call_args_list],
            [
                (REV1_PAIRING_CONTROL_UUID, b"\x01"),
                (REV1_AUTH_PASSWORD_UUID, b"TEST1234"),
                (REV1_TAG_IDENTIFY_CHAR_UUID, b"\x0a\x00"),
            ],
        )

        client.write_gatt_char.reset_mock()
        await unpair_tag_rev1(client, "TEST1234")
        self.assertEqual(
            [(c.args[0], c.args[1]) for c in client.write_gatt_char.call_args_list],
            [
                (REV1_AUTH_PASSWORD_UUID, b"TEST1234"),
                (REV1_COMMISSION_UUID, b"\x00"),
            ],
        )


    async def test_read_commissioned_reads_c402_only(self) -> None:
        client = MagicMock()
        for value, expected in (
            (b"\x01", True),
            (b"\x00", False),
            # Empty or unexpected means unknown, so callers refuse to write.
            (b"", None),
            (b"\x02", None),
            (b"\x01\x00", None),
        ):
            client.read_gatt_char = AsyncMock(return_value=value)
            self.assertIs(await read_commissioned_rev1(client), expected)
            client.read_gatt_char.assert_awaited_once_with(REV1_COMMISSION_UUID)

    def test_cell_health_only_for_rev1(self) -> None:
        chip = decode_manufacturer_payload(0x00FE, bytes.fromhex("fd112233445566" "0103" "98" + "00" * 10))
        assert chip is not None
        self.assertEqual(chip.pti_code, "FD0301")
        self.assertIsNone(chip.cell_health)


if __name__ == "__main__":
    unittest.main()
