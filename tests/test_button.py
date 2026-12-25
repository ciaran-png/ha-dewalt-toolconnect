"""Tests for the Identify button: connect, identify, always disconnect."""

from __future__ import annotations

import asyncio
import logging
import types
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import ha_stubs

ha_stubs.install()

from bleak.exc import BleakCharacteristicNotFoundError, BleakError  # noqa: E402
from common import (  # noqa: E402
    ADV_ADDRESS,
    BUTTON_HELD_FACTORY,
    COMMISSIONED,
    IBEACON,
    OTHER_TAG,
    SBD,
    APPLE,
    TAG_MAC,
    UNCOMMISSIONED,
    TEST_PASSWORD,
    capture_integration_logs,
    leaked,
)
from homeassistant.components import bluetooth  # noqa: E402
from homeassistant.exceptions import HomeAssistantError  # noqa: E402

from custom_components.dewalt_toolconnect import button, gatt  # noqa: E402
from custom_components.dewalt_toolconnect.parser import (  # noqa: E402
    REV1_AUTH_PASSWORD_UUID,
    REV1_AUTH_RESULT_UUID,
    REV1_PAIRING_CONTROL_UUID,
    REV1_TAG_IDENTIFY_CHAR_UUID,
)


def _gatt_error(code: int) -> BleakError:
    """Return a GATT error as an ESPHome proxy reports it."""
    return BleakError(f"Bluetooth GATT Error handle=13 error={code} description=x")


class _LocalGattError(BleakError):
    """A GATT error as a local adapter reports it: the code is an attribute."""

    def __init__(self, code: int) -> None:
        super().__init__(code, "GATT Protocol Error")
        self.code = code


class TestIdentifyButton(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.calls: list[str] = []
        self.client = MagicMock()

        async def _write(uuid, data, response=True):
            # Yield like a real GATT write, so concurrent presses could interleave.
            await asyncio.sleep(0)
            self.calls.append(f"write:{uuid}:{bytes(data).hex()}")
            if uuid in self.fail_on:
                raise self.fail_on[uuid]

        async def _read(uuid):
            await asyncio.sleep(0)
            self.calls.append(f"read:{uuid}")
            return b"\x01"

        async def _disconnect():
            self.calls.append("disconnect")

        self.client.write_gatt_char = AsyncMock(side_effect=_write)
        self.client.read_gatt_char = AsyncMock(side_effect=_read)
        self.client.disconnect = AsyncMock(side_effect=_disconnect)
        self.client.clear_cache = AsyncMock(return_value=True)
        self.client._connected_scanner = types.SimpleNamespace(name="Garage proxy")
        self.fail_on: dict[str, BaseException] = {}
        self.client.is_connected = True
        char = MagicMock()
        char.uuid = REV1_TAG_IDENTIFY_CHAR_UUID
        svc = MagicMock()
        svc.characteristics = [char]
        self.client.services = [svc]

        async def _connect(client_class, device, name, **kwargs):
            await asyncio.sleep(0)
            self.calls.append("connect")
            self.connect_kwargs = kwargs
            return self.client

        self.connect = AsyncMock(side_effect=_connect)
        self.ble_device = object()
        self.lookup = MagicMock(return_value=self.ble_device)
        # The newest cached advert says the tag is commissioned.
        self.last = MagicMock(return_value=self._info({SBD: COMMISSIONED}))
        for p in (
            patch.object(button, "establish_connection", self.connect),
            patch.object(bluetooth, "async_ble_device_from_address", self.lookup),
            patch.object(bluetooth, "async_last_service_info", self.last),
            patch.object(
                bluetooth,
                "async_scanner_by_source",
                lambda hass, source: types.SimpleNamespace(name="Hall proxy"),
            ),
        ):
            p.start()
            self.addCleanup(p.stop)

        self.hass = ha_stubs.FakeHass()
        self.entry = ha_stubs.ConfigEntry(
            data={"address": ADV_ADDRESS, "pti": "FE0201", "password": TEST_PASSWORD},
            unique_id=TAG_MAC,
            title="Desk tag",
        )
        self.entry.runtime_data = MagicMock(gatt_lock=asyncio.Lock())
        self.button = button.DewaltIdentifyButton(self.entry)
        self.button.hass = self.hass

    @staticmethod
    def _info(manufacturer_data: dict[int, bytes]) -> ha_stubs.BluetoothServiceInfoBleak:
        return ha_stubs.BluetoothServiceInfoBleak(
            address=ADV_ADDRESS, manufacturer_data=manufacturer_data, connectable=False
        )

    async def test_refuses_when_newest_advert_is_not_commissioned(self) -> None:
        for frame in (UNCOMMISSIONED, BUTTON_HELD_FACTORY):
            with self.subTest(frame=frame.hex()):
                self.calls.clear()
                self.last.return_value = self._info({SBD: frame})
                with self.assertRaises(HomeAssistantError) as ctx:
                    await self.button.async_press()
                self.assertEqual(ctx.exception.translation_key, "not_commissioned")
                self.assertNotIn(TEST_PASSWORD, str(ctx.exception))
                self.last.assert_called_with(self.hass, ADV_ADDRESS, connectable=False)
                # Nothing was connected or written.
                self.connect.assert_not_called()
                self.lookup.assert_not_called()
                self.assertEqual(self.calls, [])

    async def test_no_tool_connect_advert_does_not_block_identify(self) -> None:
        # No cached advert, only the iBeacon frame, or another tag's frame:
        # none of them says this tag is not commissioned.
        for info in (None, self._info({APPLE: IBEACON}), self._info({SBD: OTHER_TAG})):
            with self.subTest(info=None if info is None else info.manufacturer_data):
                self.calls.clear()
                self.last.return_value = info
                await self.button.async_press()
                self.assertIn(f"write:{REV1_TAG_IDENTIFY_CHAR_UUID}:0a00", self.calls)

    async def test_press_connects_identifies_disconnects(self) -> None:
        await self.button.async_press()
        self.lookup.assert_called_once_with(self.hass, ADV_ADDRESS, connectable=True)
        self.assertIs(self.connect.await_args.args[1], self.ble_device)
        self.assertNotIn("pair", self.connect_kwargs)
        self.assertEqual(
            self.calls,
            [
                "connect",
                f"write:{REV1_PAIRING_CONTROL_UUID}:01",
                f"write:{REV1_AUTH_PASSWORD_UUID}:{TEST_PASSWORD.encode().hex()}",
                f"write:{REV1_TAG_IDENTIFY_CHAR_UUID}:0a00",
                # c405 is read for a debug log only, after the verified writes.
                # c406 is never touched.
                f"read:{REV1_AUTH_RESULT_UUID}",
                "disconnect",
            ],
        )
        self.assertFalse(any("c406" in c for c in self.calls))

    async def test_failed_or_stalled_c405_read_never_breaks_identify(self) -> None:
        async def _stall(uuid):
            await asyncio.sleep(5)

        for failure in (BleakError("read not permitted"), TimeoutError(), _stall):
            with self.subTest(failure=repr(failure)):
                self.calls.clear()
                self.client.read_gatt_char.side_effect = failure
                with patch.object(gatt, "AUTH_RESULT_READ_TIMEOUT_SECONDS", 0.05):
                    await asyncio.wait_for(self.button.async_press(), 2)
                self.assertIn(f"write:{REV1_TAG_IDENTIFY_CHAR_UUID}:0a00", self.calls)
                self.assertEqual(self.calls[-1], "disconnect")

    async def test_password_change_applies_without_reload(self) -> None:
        self.entry.data["password"] = "NEWPW002"
        await self.button.async_press()
        self.assertIn(f"write:{REV1_AUTH_PASSWORD_UUID}:{b'NEWPW002'.hex()}", self.calls)

    async def test_out_of_range(self) -> None:
        self.lookup.return_value = None
        with self.assertRaises(HomeAssistantError) as ctx:
            await self.button.async_press()
        self.assertEqual(ctx.exception.translation_key, "out_of_range")
        self.connect.assert_not_called()

    async def test_no_password(self) -> None:
        del self.entry.data["password"]
        with self.assertRaises(HomeAssistantError) as ctx:
            await self.button.async_press()
        self.assertEqual(ctx.exception.translation_key, "no_password")
        self.lookup.assert_not_called()

    async def test_bad_stored_password(self) -> None:
        self.entry.data["password"] = "nope"
        with self.assertRaises(HomeAssistantError) as ctx:
            await self.button.async_press()
        self.assertEqual(ctx.exception.translation_key, "invalid_password")
        self.assertNotIn("nope", str(ctx.exception))

    async def test_connect_failure(self) -> None:
        self.connect.side_effect = BleakError("no route")
        with capture_integration_logs() as records, self.assertRaises(HomeAssistantError) as ctx:
            await self.button.async_press()
        self.assertEqual(ctx.exception.translation_key, "cannot_connect")
        # The cause and the receiver that heard the tag are in the debug log.
        text = "\n".join(r.getMessage() for r in records)
        self.assertIn("no route", text)
        self.assertIn("Hall proxy", text)

    async def _press_fails(self) -> str | None:
        """Press the button, expect an error, and return its translation key."""
        self.calls.clear()
        self.client.disconnect.reset_mock()
        with self.assertRaises(HomeAssistantError) as ctx:
            await self.button.async_press()
        self.assertNotIn(TEST_PASSWORD, str(ctx.exception))
        self.assertEqual(self.calls[-1], "disconnect")
        self.client.disconnect.assert_awaited_once()
        return ctx.exception.translation_key

    async def test_refusal_after_the_password_asks_for_it_again(self) -> None:
        for char in (REV1_AUTH_PASSWORD_UUID, REV1_TAG_IDENTIFY_CHAR_UUID):
            for error in (_gatt_error(8), _LocalGattError(8)):
                with self.subTest(char=char, error=repr(error)):
                    self.entry.reauth_started = False
                    self.fail_on = {char: error}
                    self.assertEqual(await self._press_fails(), "identify_refused")
                    self.assertTrue(self.entry.reauth_started)

    async def test_other_bluetooth_errors_never_blame_the_password(self) -> None:
        cases = [
            # The first write is refused before the password was sent.
            (REV1_PAIRING_CONTROL_UUID, _gatt_error(8)),
            (REV1_PAIRING_CONTROL_UUID, _gatt_error(133)),
            # After the password, but not a refusal by the tag.
            (REV1_AUTH_PASSWORD_UUID, _gatt_error(133)),
            # Insufficient authentication: the link is not paired.
            (REV1_AUTH_PASSWORD_UUID, _gatt_error(5)),
            # The code is the first one: the description is free text.
            (REV1_AUTH_PASSWORD_UUID, BleakError(f"{_gatt_error(133)} error=8")),
            (REV1_AUTH_PASSWORD_UUID, _LocalGattError(5)),
            (REV1_AUTH_PASSWORD_UUID, BleakError("something else")),
            (REV1_TAG_IDENTIFY_CHAR_UUID, _gatt_error(14)),
        ]
        for char, error in cases:
            with self.subTest(char=char, error=repr(error)):
                self.fail_on = {char: error}
                with capture_integration_logs() as records:
                    self.assertEqual(await self._press_fails(), "identify_failed")
                self.assertFalse(getattr(self.entry, "reauth_started", False))
                self.assertTrue(any(str(error) in r.getMessage() for r in records))
                self.client.clear_cache.assert_not_awaited()

    async def test_refusal_with_the_link_gone_never_blames_the_password(self) -> None:
        self.fail_on = {REV1_AUTH_PASSWORD_UUID: _gatt_error(8)}
        self.client.is_connected = False
        self.assertEqual(await self._press_fails(), "identify_failed")
        self.assertFalse(getattr(self.entry, "reauth_started", False))

    async def test_missing_characteristic_clears_the_service_cache(self) -> None:
        for clear in (AsyncMock(return_value=True), AsyncMock(side_effect=BleakError("no"))):
            for char in (REV1_PAIRING_CONTROL_UUID, REV1_TAG_IDENTIFY_CHAR_UUID):
                with self.subTest(clear=clear.side_effect, char=char):
                    clear.reset_mock()
                    self.client.clear_cache = clear
                    self.fail_on = {char: BleakCharacteristicNotFoundError(char)}
                    self.assertEqual(await self._press_fails(), "identify_failed")
                    clear.assert_awaited_once()
                    self.assertFalse(getattr(self.entry, "reauth_started", False))

    async def test_unexpected_authentication_result_is_a_warning(self) -> None:
        # What a wrong password reads is not known, so the press does not fail.
        for value, warned in ((b"\x01", False), (b"\x00", True), (b"", True)):
            with self.subTest(value=value):
                self.client.read_gatt_char.side_effect = None
                self.client.read_gatt_char.return_value = value
                with capture_integration_logs() as records:
                    await self.button.async_press()
                levels = [r.levelno for r in records]
                self.assertEqual(logging.WARNING in levels, warned)
                self.assertFalse(getattr(self.entry, "reauth_started", False))
                self.assertEqual(leaked(records, TEST_PASSWORD), [])

    async def test_debug_log_tells_the_whole_session(self) -> None:
        with capture_integration_logs() as records:
            await self.button.async_press()
        text = "\n".join(r.getMessage() for r in records)
        for part in (
            "last heard by Hall proxy",
            "connected to Desk tag through Garage proxy in",
            "acknowledged pairing control (c401)",
            "acknowledged the password (c404)",
            "acknowledged Identify",
            "Desk tag acknowledged every write",
        ):
            self.assertIn(part, text)
        self.assertEqual(leaked(records, TEST_PASSWORD), [])
        self.assertNotIn(TEST_PASSWORD.encode().hex(), text)

    async def test_timeout_still_disconnects_and_disconnect_error_is_swallowed(self) -> None:
        self.client.write_gatt_char.side_effect = TimeoutError
        self.client.disconnect.side_effect = BleakError("already gone")
        with self.assertRaises(HomeAssistantError) as ctx:
            await self.button.async_press()
        # A timeout says nothing about the password.
        self.assertEqual(ctx.exception.translation_key, "identify_failed")
        self.assertFalse(getattr(self.entry, "reauth_started", False))
        self.client.disconnect.assert_awaited_once()

    async def test_dropped_link_is_not_a_password_problem(self) -> None:
        self.client.write_gatt_char.side_effect = BleakError("Not connected")
        self.client.is_connected = False
        with self.assertRaises(HomeAssistantError) as ctx:
            await self.button.async_press()
        self.assertEqual(ctx.exception.translation_key, "identify_failed")
        self.assertFalse(getattr(self.entry, "reauth_started", False))
        self.client.disconnect.assert_awaited_once()

    async def test_stalled_write_is_capped_and_disconnects(self) -> None:
        async def _stall(uuid, data, response=True):
            await asyncio.sleep(5)

        self.client.write_gatt_char.side_effect = _stall
        with patch.object(button, "GATT_SESSION_TIMEOUT_SECONDS", 0.05):
            with self.assertRaises(HomeAssistantError) as ctx:
                await asyncio.wait_for(self.button.async_press(), 2)
        self.assertEqual(ctx.exception.translation_key, "identify_failed")
        self.client.disconnect.assert_awaited_once()
        self.assertFalse(self.entry.runtime_data.gatt_lock.locked())

    async def test_stored_password_is_normalized_before_writing(self) -> None:
        self.entry.data["password"] = " testpw01 "
        await self.button.async_press()
        self.assertIn(
            f"write:{REV1_AUTH_PASSWORD_UUID}:{TEST_PASSWORD.encode().hex()}", self.calls
        )

    async def test_password_never_in_logs_or_errors(self) -> None:
        failures = [
            None,
            BleakError("Insufficient authentication"),
            TimeoutError(),
        ]
        for failure in failures:
            with self.subTest(failure=repr(failure)):
                self.client.write_gatt_char.side_effect = failure
                with capture_integration_logs() as records:
                    try:
                        await self.button.async_press()
                    except HomeAssistantError as err:
                        self.assertNotIn(TEST_PASSWORD, str(err))
                        self.assertNotIn(TEST_PASSWORD, repr(err.__cause__))
                # The capture works: Identify always logs at least one line.
                self.assertTrue(records)
                self.assertEqual(leaked(records, TEST_PASSWORD), [])

    async def test_presses_are_serialized(self) -> None:
        await asyncio.gather(self.button.async_press(), self.button.async_press())
        # Each session is connect ... disconnect with no interleaving.
        self.assertEqual(self.calls.count("connect"), 2)
        first_disconnect = self.calls.index("disconnect")
        self.assertEqual(self.calls.index("connect", 1), first_disconnect + 1)


if __name__ == "__main__":
    unittest.main()
