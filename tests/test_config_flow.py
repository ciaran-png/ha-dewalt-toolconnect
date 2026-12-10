"""Tests for the config flow and options flow, using HA stubs and mocks."""

from __future__ import annotations

import asyncio
import unittest
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import ha_stubs

ha_stubs.install()

from bleak.exc import BleakCharacteristicNotFoundError, BleakError  # noqa: E402
from common import (  # noqa: E402
    ADV_ADDRESS,
    APPLE,
    BUTTON_HELD_COMMISSIONED,
    BUTTON_HELD_FACTORY,
    CHIP,
    COMMISSIONED,
    IBEACON,
    OTHER_TAG,
    SBD,
    TAG_MAC,
    TEST_PASSWORD,
    UNCOMMISSIONED,
    capture_integration_logs,
    leaked,
)
from homeassistant.components import bluetooth  # noqa: E402

from custom_components.dewalt_toolconnect import config_flow  # noqa: E402
from custom_components.dewalt_toolconnect.config_flow import (  # noqa: E402
    DewaltToolConnectConfigFlow,
    DewaltToolConnectOptionsFlow,
)
from custom_components.dewalt_toolconnect.parser import (  # noqa: E402
    REV1_AUTH_PASSWORD_UUID,
    REV1_BEACON_UUID,
    REV1_COMMISSION_UUID,
)


def _info(mfr, address=ADV_ADDRESS):
    return bluetooth.BluetoothServiceInfoBleak(address=address, manufacturer_data=mfr)


async def _run(coro):
    """Run a flow step and turn AbortFlow into an abort result, as HA does."""
    try:
        return await coro
    except ha_stubs.AbortFlow as err:
        return {"type": "abort", "reason": err.reason}


def _flow(entries=None) -> DewaltToolConnectConfigFlow:
    flow = DewaltToolConnectConfigFlow()
    flow.hass = ha_stubs.FakeHass(entries)
    return flow


class TestBluetoothDiscovery(unittest.IsolatedAsyncioTestCase):
    async def test_factory_tag_offers_commissioning(self) -> None:
        flow = _flow()
        result = await _run(flow.async_step_bluetooth(_info({SBD: UNCOMMISSIONED})))
        self.assertEqual(result["type"], "menu")
        self.assertEqual(result["menu_options"], ["commission", "password", "passive_only"])
        self.assertEqual(flow.unique_id, TAG_MAC)
        self.assertIn("name", flow.context["title_placeholders"])

    async def test_commissioned_tag_offers_password(self) -> None:
        flow = _flow()
        result = await _run(flow.async_step_bluetooth(_info({SBD: COMMISSIONED, APPLE: IBEACON})))
        self.assertEqual(result["menu_options"], ["password", "passive_only"])

    async def test_unverified_model_is_passive_only(self) -> None:
        flow = _flow()
        result = await _run(flow.async_step_bluetooth(_info({SBD: CHIP})))
        self.assertEqual(result["menu_options"], ["passive_only"])

    async def test_not_supported(self) -> None:
        result = await _run(_flow().async_step_bluetooth(_info({APPLE: IBEACON})))
        self.assertEqual(result, {"type": "abort", "reason": "not_supported"})

    async def test_already_configured_updates_address(self) -> None:
        entry = ha_stubs.ConfigEntry(
            data={"address": "11:11:11:11:11:11", "pti": "FE0201"}, unique_id=TAG_MAC
        )
        flow = _flow([entry])
        result = await _run(flow.async_step_bluetooth(_info({SBD: COMMISSIONED})))
        self.assertEqual(result, {"type": "abort", "reason": "already_configured"})
        self.assertEqual(entry.data["address"], ADV_ADDRESS)


class TestUserStep(unittest.IsolatedAsyncioTestCase):
    async def test_lists_tags_keyed_by_embedded_mac(self) -> None:
        configured = ha_stubs.ConfigEntry(data={}, unique_id="66:55:44:33:22:11")
        flow = _flow([configured])
        seen = [
            _info({SBD: COMMISSIONED}, "AA:AA:AA:AA:AA:01"),
            _info({SBD: COMMISSIONED}, "AA:AA:AA:AA:AA:02"),  # same tag, second path
            _info({SBD: OTHER_TAG}, "AA:AA:AA:AA:AA:03"),  # already configured
            _info({APPLE: IBEACON}, "AA:AA:AA:AA:AA:04"),  # not a tag
        ]
        with patch.object(bluetooth, "async_discovered_service_info", return_value=seen) as disc:
            result = await _run(flow.async_step_user())
            disc.assert_called_once_with(flow.hass, False)
        self.assertEqual(result["type"], "form")
        self.assertEqual(list(flow._discovered), [TAG_MAC])
        schema = result["data_schema"]
        self.assertEqual(schema({"address": TAG_MAC}), {"address": TAG_MAC})

        result = await _run(flow.async_step_user({"address": TAG_MAC}))
        self.assertEqual(result["type"], "menu")
        self.assertEqual(flow.unique_id, TAG_MAC)

    async def test_no_devices(self) -> None:
        flow = _flow()
        with patch.object(bluetooth, "async_discovered_service_info", return_value=[]):
            result = await _run(flow.async_step_user())
        self.assertEqual(result, {"type": "abort", "reason": "no_devices_found"})


class TestPasswordAndPassive(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.flow = _flow()
        await _run(self.flow.async_step_bluetooth(_info({SBD: COMMISSIONED})))

    async def test_password_form_and_validation(self) -> None:
        result = await self.flow.async_step_password()
        self.assertEqual(result["step_id"], "password")
        for bad in ["SHORT", "TESTPW0!", "TESTPW012"]:
            result = await self.flow.async_step_password({"password": bad})
            self.assertEqual(result["errors"], {"password": "invalid_password"})
            self.assertNotIn(bad, repr(result))

    async def test_password_creates_entry(self) -> None:
        result = await self.flow.async_step_password({"password": TEST_PASSWORD.lower()})
        self.assertEqual(result["type"], "create_entry")
        self.assertEqual(
            result["data"],
            {"address": ADV_ADDRESS, "pti": "FE0201", "password": TEST_PASSWORD},
        )
        self.assertEqual(result["title"], "DCE041 Tool Connect Tag (Rev 1) BBAA")

    async def test_passive_only(self) -> None:
        result = await self.flow.async_step_passive_only()
        self.assertEqual(result["data"], {"address": ADV_ADDRESS, "pti": "FE0201"})


class TestCommission(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.flow = _flow()
        await _run(self.flow.async_step_bluetooth(_info({SBD: UNCOMMISSIONED})))
        self.client = MagicMock()
        self.client.is_connected = True
        self.writes: list[tuple[str, bytes]] = []
        self.fail_on: dict[str, BaseException] = {}

        async def _write(char, data, response=True):
            self.writes.append((char, bytes(data)))
            if char in self.fail_on:
                raise self.fail_on.pop(char)

        self.client.write_gatt_char = AsyncMock(side_effect=_write)
        # c402 reads 00 (unpaired), c403 reads zero (no first pairing date).
        self.c402 = b"\x00"

        async def _read(char):
            if char == REV1_COMMISSION_UUID:
                if isinstance(self.c402, BaseException):
                    raise self.c402
                return self.c402
            return b"\x00\x00\x00\x00"

        self.client.read_gatt_char = AsyncMock(side_effect=_read)
        self.client.disconnect = AsyncMock()
        self.ble_device = object()
        self.connect = AsyncMock(return_value=self.client)
        self.wait = AsyncMock()
        self.last = MagicMock(return_value=None)
        self.gen = MagicMock(return_value=TEST_PASSWORD)
        self.patches = [
            patch.object(bluetooth, "async_process_advertisements", self.wait),
            patch.object(bluetooth, "async_last_service_info", self.last),
            patch.object(
                bluetooth, "async_ble_device_from_address", MagicMock(return_value=self.ble_device)
            ),
            patch.object(config_flow, "establish_connection", self.connect),
            patch.object(config_flow, "generate_owner_password", self.gen),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    async def test_form_first(self) -> None:
        result = await self.flow.async_step_commission()
        self.assertEqual(result["type"], "form")
        self.assertEqual(result["description_placeholders"]["wait"], "30")
        self.wait.assert_not_called()

    async def test_success_shows_password_once_in_created_entry(self) -> None:
        result = await self.flow.async_step_commission({})
        self.assertEqual(result["type"], "create_entry")
        data = result["data"]
        self.assertEqual(data["password"], TEST_PASSWORD)
        self.assertEqual(data["address"], ADV_ADDRESS)
        beacon = uuid.UUID(data["beacon_uuid"])
        # The entry already exists when the password is shown, so closing the
        # dialog cannot lose it.
        self.assertEqual(result["description"], "commissioned")
        self.assertEqual(result["description_placeholders"]["password"], TEST_PASSWORD)
        # Waited for the button-held advert from this tag only.
        args = self.wait.await_args_list[0].args
        callback_fn, matcher, mode, timeout = args[1], args[2], args[3], args[4]
        self.assertEqual(matcher, {"address": ADV_ADDRESS, "connectable": False})
        self.assertIs(mode, bluetooth.BluetoothScanningMode.PASSIVE)
        self.assertEqual(timeout, 30)
        self.assertTrue(callback_fn(_info({SBD: BUTTON_HELD_FACTORY})))
        self.assertFalse(callback_fn(_info({SBD: UNCOMMISSIONED})))
        self.assertFalse(callback_fn(_info({APPLE: IBEACON})))
        # A commissioned tag with its button held must never start commissioning.
        self.assertFalse(callback_fn(_info({SBD: BUTTON_HELD_COMMISSIONED})))
        # Connected with bonding, read c402 first, ran the verified writes, disconnected.
        self.assertIs(self.connect.await_args.args[1], self.ble_device)
        self.assertTrue(self.connect.await_args.kwargs["pair"])
        self.assertEqual(self.client.read_gatt_char.await_args_list[0].args[0], REV1_COMMISSION_UUID)
        self.assertEqual(self.writes[0][0], REV1_AUTH_PASSWORD_UUID)
        self.assertEqual(self.writes[-1], (REV1_COMMISSION_UUID, b"\x01"))
        self.assertIn((REV1_BEACON_UUID, beacon.bytes), self.writes)
        self.client.disconnect.assert_awaited_once()

    async def test_tag_reports_commissioned_on_c402_aborts_without_writes(self) -> None:
        self.c402 = b"\x01"
        result = await _run(self.flow.async_step_commission({}))
        self.assertEqual(result, {"type": "abort", "reason": "already_commissioned"})
        self.assertEqual(self.writes, [])
        self.client.disconnect.assert_awaited_once()

    async def test_newest_advert_commissioned_aborts_before_waiting(self) -> None:
        # The menu came from an old discovery advert. The tag is commissioned now.
        self.last.return_value = _info({SBD: COMMISSIONED})
        result = await _run(self.flow.async_step_commission({}))
        self.assertEqual(result, {"type": "abort", "reason": "already_commissioned"})
        self.wait.assert_not_called()
        self.connect.assert_not_called()

    async def test_refused_c402_read_goes_on_from_the_advert(self) -> None:
        # Seen through an ESPHome proxy: the factory tag refuses the c402 read
        # (GATT error 8) and the link stays up. The button-held advert already
        # said "not commissioned", so the verified writes run.
        self.c402 = BleakError("Bluetooth GATT Error handle=13 error=8")
        result = await self.flow.async_step_commission({})
        self.assertEqual(result["type"], "create_entry")
        self.assertEqual(result["data"]["password"], TEST_PASSWORD)
        self.assertEqual(self.writes[0], (REV1_AUTH_PASSWORD_UUID, TEST_PASSWORD.encode()))
        self.assertEqual(self.writes[-1], (REV1_COMMISSION_UUID, b"\x01"))
        self.client.disconnect.assert_awaited_once()
        # The confirm wait never ran: the writes were acknowledged.
        self.assertEqual(self.wait.await_count, 1)

    async def test_c402_read_error_after_link_loss_writes_nothing(self) -> None:
        async def _drop(char):
            self.client.is_connected = False
            raise BleakError("disconnected")

        self.client.read_gatt_char.side_effect = _drop
        result = await self.flow.async_step_commission({})
        self.assertEqual(result["errors"], {"base": "status_unreadable"})
        self.assertEqual(self.writes, [])
        self.assertFalse(self.flow._writes_attempted)
        self.client.disconnect.assert_awaited_once()

    async def test_missing_c402_writes_nothing(self) -> None:
        self.c402 = BleakCharacteristicNotFoundError(REV1_COMMISSION_UUID)
        result = await self.flow.async_step_commission({})
        self.assertEqual(result["errors"], {"base": "status_unreadable"})
        self.assertEqual(self.writes, [])
        self.client.disconnect.assert_awaited_once()

    async def test_c402_read_timeout_writes_nothing(self) -> None:
        self.c402 = TimeoutError()
        result = await self.flow.async_step_commission({})
        self.assertEqual(result["errors"], {"base": "status_unreadable"})
        self.assertEqual(self.writes, [])
        self.client.disconnect.assert_awaited_once()

    async def test_refused_c402_read_still_never_writes_over_01_or_unknown(self) -> None:
        # The fallback covers only a refused read. A successful read of 01 or
        # of an unknown value keeps its no-write outcome.
        for value, expected in (
            (b"\x01", {"type": "abort", "reason": "already_commissioned"}),
            (b"\x02", None),
        ):
            with self.subTest(value=value):
                self.c402 = value
                self.writes.clear()
                result = await _run(self.flow.async_step_commission({}))
                if expected is None:
                    self.assertEqual(result["errors"], {"base": "status_unreadable"})
                else:
                    self.assertEqual(result, expected)
                self.assertEqual(self.writes, [])

    async def test_empty_or_unexpected_c402_writes_nothing(self) -> None:
        for value in (b"", b"\x02", b"\x00\x00"):
            with self.subTest(value=value):
                self.c402 = value
                self.writes.clear()
                self.client.disconnect.reset_mock()
                result = await self.flow.async_step_commission({})
                self.assertEqual(result["errors"], {"base": "status_unreadable"})
                self.assertEqual(self.writes, [])
                self.client.disconnect.assert_awaited_once()

    async def test_lost_reply_on_final_write_is_confirmed_from_adverts(self) -> None:
        self.fail_on[REV1_COMMISSION_UUID] = BleakError("no response")
        result = await self.flow.async_step_commission({})
        self.assertEqual(result["type"], "create_entry")
        self.assertEqual(result["data"]["password"], TEST_PASSWORD)
        self.assertEqual(self.wait.await_count, 2)
        confirm = self.wait.await_args_list[1].args[1]
        self.assertTrue(confirm(_info({SBD: COMMISSIONED})))
        self.assertFalse(confirm(_info({SBD: UNCOMMISSIONED})))
        self.client.disconnect.assert_awaited_once()

    async def test_failure_keeps_password_and_retry_reuses_it(self) -> None:
        self.fail_on[REV1_BEACON_UUID] = BleakError("refused")
        self.wait.side_effect = [None, TimeoutError, None]
        result = await self.flow.async_step_commission({})
        self.assertEqual(result["errors"], {"base": "commission_failed"})
        first_beacon = next(d for c, d in self.writes if c == REV1_BEACON_UUID)
        self.writes.clear()
        result = await self.flow.async_step_commission({})
        self.assertEqual(result["type"], "create_entry")
        self.gen.assert_called_once()
        self.assertEqual(self.writes[0], (REV1_AUTH_PASSWORD_UUID, TEST_PASSWORD.encode()))
        self.assertEqual(result["data"]["beacon_uuid"], str(uuid.UUID(bytes=first_beacon)))

    async def test_retry_after_unconfirmed_failure_recovers_our_commission(self) -> None:
        self.fail_on[REV1_COMMISSION_UUID] = BleakError("no response")
        self.wait.side_effect = [None, TimeoutError]
        result = await self.flow.async_step_commission({})
        self.assertEqual(result["errors"], {"base": "commission_failed"})
        # The tag shows commissioned later. This flow wrote its password, so
        # the commission is ours and the password must be kept.
        self.last.return_value = _info({SBD: COMMISSIONED})
        self.connect.reset_mock()
        result = await self.flow.async_step_commission({})
        self.assertEqual(result["type"], "create_entry")
        self.assertEqual(result["data"]["password"], TEST_PASSWORD)
        self.connect.assert_not_called()

    async def test_stalled_session_is_capped(self) -> None:
        async def _stall(char, data, response=True):
            await asyncio.sleep(5)

        self.client.write_gatt_char.side_effect = _stall
        self.wait.side_effect = [None, TimeoutError]
        with patch.object(config_flow, "GATT_SESSION_TIMEOUT_SECONDS", 0.05):
            result = await asyncio.wait_for(self.flow.async_step_commission({}), 2)
        self.assertEqual(result["errors"], {"base": "commission_failed"})
        self.client.disconnect.assert_awaited_once()

    async def test_no_button_press(self) -> None:
        self.wait.side_effect = TimeoutError
        result = await self.flow.async_step_commission({})
        self.assertEqual(result["errors"], {"base": "no_button_press"})
        self.connect.assert_not_called()

    async def test_not_connectable(self) -> None:
        with patch.object(bluetooth, "async_ble_device_from_address", MagicMock(return_value=None)):
            result = await self.flow.async_step_commission({})
        self.assertEqual(result["errors"], {"base": "not_connectable"})

    async def test_cannot_connect(self) -> None:
        self.connect.side_effect = BleakError("boom")
        result = await self.flow.async_step_commission({})
        self.assertEqual(result["errors"], {"base": "cannot_connect"})

    async def test_write_refused_still_disconnects(self) -> None:
        self.fail_on[REV1_AUTH_PASSWORD_UUID] = BleakError("refused")
        self.wait.side_effect = [None, TimeoutError]
        result = await self.flow.async_step_commission({})
        self.assertEqual(result["errors"], {"base": "commission_failed"})
        self.client.disconnect.assert_awaited_once()

    async def test_password_never_in_logs_or_errors(self) -> None:
        self.fail_on[REV1_BEACON_UUID] = BleakError("refused")
        self.wait.side_effect = [None, TimeoutError]
        with capture_integration_logs() as records:
            result = await self.flow.async_step_commission({})
            # A refused c402 read logs the error and a traceback.
            self.c402 = BleakError("Bluetooth GATT Error handle=13 error=8")
            self.fail_on[REV1_BEACON_UUID] = BleakError("refused")
            self.wait.side_effect = [None, TimeoutError]
            await self.flow.async_step_commission({})
            self.connect.side_effect = BleakError("boom")
            self.wait.side_effect = None
            await self.flow.async_step_commission({})
        self.assertTrue(records)
        self.assertEqual(leaked(records, TEST_PASSWORD), [])
        self.assertNotIn(TEST_PASSWORD, repr(result))


class TestOptionsFlow(unittest.IsolatedAsyncioTestCase):
    def _options(self, data):
        entry = ha_stubs.ConfigEntry(data=data, unique_id=TAG_MAC)
        flow = DewaltToolConnectOptionsFlow()
        flow.hass = ha_stubs.FakeHass([entry])
        flow.config_entry = entry
        return flow, entry

    async def test_factory(self) -> None:
        entry = ha_stubs.ConfigEntry(data={}, unique_id=TAG_MAC)
        self.assertIsInstance(
            DewaltToolConnectConfigFlow.async_get_options_flow(entry), DewaltToolConnectOptionsFlow
        )

    async def test_form_never_shows_password(self) -> None:
        flow, _ = self._options({"address": ADV_ADDRESS, "password": TEST_PASSWORD})
        result = await flow.async_step_init()
        self.assertEqual(result["description_placeholders"], {"has_password": "yes"})
        self.assertNotIn(TEST_PASSWORD, repr(result))

    async def test_set_password(self) -> None:
        flow, entry = self._options({"address": ADV_ADDRESS})
        result = await flow.async_step_init({"password": " testpw01 ", "clear_password": False})
        self.assertEqual(result["type"], "create_entry")
        self.assertEqual(entry.data["password"], TEST_PASSWORD)

    async def test_invalid_password(self) -> None:
        flow, entry = self._options({"address": ADV_ADDRESS, "password": TEST_PASSWORD})
        result = await flow.async_step_init({"password": "BAD", "clear_password": False})
        self.assertEqual(result["errors"], {"password": "invalid_password"})
        self.assertEqual(entry.data["password"], TEST_PASSWORD)

    async def test_empty_keeps_and_clear_removes(self) -> None:
        flow, entry = self._options({"address": ADV_ADDRESS, "password": TEST_PASSWORD})
        await flow.async_step_init({"password": "", "clear_password": False})
        self.assertEqual(entry.data["password"], TEST_PASSWORD)
        self.assertEqual(flow.hass.config_entries.reloads, [])
        await flow.async_step_init({"clear_password": True})
        self.assertNotIn("password", entry.data)
        # The Identify button goes away, so the entry reloads.
        self.assertEqual(flow.hass.config_entries.reloads, [entry.entry_id])

    async def test_reload_only_when_password_presence_changes(self) -> None:
        flow, entry = self._options({"address": ADV_ADDRESS, "password": TEST_PASSWORD})
        await flow.async_step_init({"password": "NEWPW002", "clear_password": False})
        self.assertEqual(entry.data["password"], "NEWPW002")
        self.assertEqual(flow.hass.config_entries.reloads, [])
        flow, entry = self._options({"address": ADV_ADDRESS})
        await flow.async_step_init({"password": TEST_PASSWORD, "clear_password": False})
        self.assertEqual(flow.hass.config_entries.reloads, [entry.entry_id])


if __name__ == "__main__":
    unittest.main()
