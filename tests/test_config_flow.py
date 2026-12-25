"""Tests for the config flow and options flow, using HA stubs and mocks."""

from __future__ import annotations

import asyncio
import types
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


async def _commission(flow):
    """Press Next on the commission form and drive the progress steps.

    A failure lands on the commission_failed menu; it is reported in the old
    form shape (errors base) so the safety tests read the same as before.
    """
    result = await _run(flow.async_step_commission({}))
    while result["type"] in ("progress", "progress_done"):
        if result["type"] == "progress":
            await result["progress_task"]
            step = result["step_id"]
        else:
            step = result["next_step_id"]
        result = await _run(getattr(flow, f"async_step_{step}")())
    if result["type"] == "menu" and result["step_id"] == "commission_failed":
        return {
            "type": "form",
            "step_id": "commission",
            "errors": {"base": flow._failure},
            "menu": result,
        }
    return result


def _flow(entries=None) -> DewaltToolConnectConfigFlow:
    flow = DewaltToolConnectConfigFlow()
    flow.hass = ha_stubs.FakeHass(entries)
    return flow


class TestBluetoothDiscovery(unittest.IsolatedAsyncioTestCase):
    async def test_factory_tag_offers_commissioning(self) -> None:
        flow = _flow()
        result = await _run(flow.async_step_bluetooth(_info({SBD: UNCOMMISSIONED})))
        self.assertEqual(result["type"], "menu")
        # A factory tag has no password, so the menu does not ask for one.
        self.assertEqual(result["menu_options"], ["commission", "passive_only"])
        self.assertEqual(result["step_id"], "setup_new")
        self.assertEqual(flow.unique_id, TAG_MAC)
        self.assertEqual(flow.context["title_placeholders"], {"name": "DEWALT tag BBAA"})
        self.assertEqual(result["description_placeholders"], {"name": "DEWALT tag BBAA"})

    async def test_commissioned_tag_offers_password(self) -> None:
        flow = _flow()
        result = await _run(flow.async_step_bluetooth(_info({SBD: COMMISSIONED, APPLE: IBEACON})))
        self.assertEqual(result["menu_options"], ["password", "passive_only"])

    async def test_unverified_model_is_passive_only(self) -> None:
        flow = _flow()
        result = await _run(flow.async_step_bluetooth(_info({SBD: CHIP})))
        # One choice is no choice: a plain confirm screen instead of a menu.
        self.assertEqual((result["type"], result["step_id"]), ("form", "confirm"))
        result = await _run(flow.async_step_confirm({}))
        self.assertEqual(result["type"], "create_entry")
        self.assertNotIn("password", result["data"])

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
        self.assertEqual(list(flow._discovered), [TAG_MAC])
        # Only one new tag is heard, so the list is skipped.
        self.assertEqual(result["type"], "menu")
        self.assertEqual(flow.unique_id, TAG_MAC)
        # The menu title has its name on this path too.
        self.assertEqual(flow.context["title_placeholders"], {"name": "DEWALT tag BBAA"})

    async def test_two_tags_show_a_list(self) -> None:
        flow = _flow()
        seen = [_info({SBD: COMMISSIONED}, "AA:AA:AA:AA:AA:01"), _info({SBD: OTHER_TAG}, "AA:AA:AA:AA:AA:03")]
        with patch.object(bluetooth, "async_discovered_service_info", return_value=seen):
            result = await _run(flow.async_step_user())
        self.assertEqual((result["type"], result["step_id"]), ("form", "user"))

    async def test_no_bluetooth(self) -> None:
        flow = _flow()
        with patch.object(bluetooth, "async_scanner_count", return_value=0):
            result = await _run(flow.async_step_user())
        self.assertEqual(result, {"type": "abort", "reason": "no_bluetooth"})

    async def test_no_devices_listens_then_stops(self) -> None:
        flow = _flow()
        wait = AsyncMock(side_effect=TimeoutError)
        with (
            patch.object(bluetooth, "async_discovered_service_info", return_value=[]),
            patch.object(bluetooth, "async_process_advertisements", wait),
        ):
            result = await _run(flow.async_step_user())
            self.assertEqual((result["type"], result["step_id"]), ("progress", "searching"))
            await result["progress_task"]
            result = await _run(flow.async_step_searching())
            self.assertEqual(result, {"type": "progress_done", "next_step_id": "nothing_found"})
            result = await _run(flow.async_step_nothing_found())
        self.assertEqual(result, {"type": "abort", "reason": "no_devices_found"})
        self.assertEqual(wait.await_args.args[4], 30)

    async def test_tag_heard_while_listening(self) -> None:
        flow = _flow()
        heard: list = []
        seen = [_info({SBD: UNCOMMISSIONED})]

        async def _wait(*args):
            heard.extend(seen)

        with (
            patch.object(bluetooth, "async_discovered_service_info", return_value=heard),
            patch.object(bluetooth, "async_process_advertisements", AsyncMock(side_effect=_wait)),
        ):
            result = await _run(flow.async_step_user())
            await result["progress_task"]
            result = await _run(flow.async_step_searching())
            self.assertEqual(result, {"type": "progress_done", "next_step_id": "user"})
            result = await _run(flow.async_step_user())
        # One tag heard: straight to its menu, no list.
        self.assertEqual((result["type"], result["step_id"]), ("menu", "setup_new"))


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
        self.assertEqual(result["title"], "DEWALT tag BBAA")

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
        self.client.clear_cache = AsyncMock(return_value=True)
        self.client._connected_scanner = types.SimpleNamespace(name="Garage proxy")
        self.ble_device = object()
        self.connect = AsyncMock(return_value=self.client)
        self.wait = AsyncMock()
        self.last = MagicMock(return_value=None)
        self.gen = MagicMock(return_value=TEST_PASSWORD)
        self.patches = [
            patch.object(bluetooth, "async_process_advertisements", self.wait),
            patch.object(bluetooth, "async_last_service_info", self.last),
            patch.object(
                bluetooth,
                "async_scanner_by_source",
                lambda hass, source: types.SimpleNamespace(name="Hall proxy"),
            ),
            patch.object(
                bluetooth, "async_ble_device_from_address", MagicMock(return_value=self.ble_device)
            ),
            patch.object(config_flow, "establish_connection", self.connect),
            patch.object(config_flow, "generate_owner_password", self.gen),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    async def test_closing_the_dialog_mid_write_still_saves_the_password(self) -> None:
        self.flow.hass.config_entries.flow = MagicMock()
        self.flow.hass.config_entries.flow.async_init = AsyncMock()
        gate = asyncio.Event()
        real_read = self.client.read_gatt_char.side_effect

        async def _slow_read(char):
            await gate.wait()
            return await real_read(char)

        self.client.read_gatt_char.side_effect = _slow_read
        result = await self.flow.async_step_commission({})
        await result["progress_task"]
        await self.flow.async_step_wait_for_button()
        result = await self.flow.async_step_writing()
        self.assertEqual(result["type"], "progress")
        # The user closes the dialog: HA cancels the progress task and removes the flow.
        result["progress_task"].cancel()
        self.flow.async_remove()
        gate.set()
        for _ in range(20):
            await asyncio.sleep(0)
        # The writes still finished, and the password went into a new entry.
        self.assertEqual(self.writes[-1], (REV1_COMMISSION_UUID, b"\x01"))
        init = self.flow.hass.config_entries.flow.async_init
        init.assert_awaited_once()
        self.assertEqual(init.await_args.kwargs["context"], {"source": "import"})
        self.assertEqual(init.await_args.kwargs["data"]["password"], TEST_PASSWORD)
        result = await _flow().async_step_import(init.await_args.kwargs["data"])
        self.assertEqual(result["data"]["password"], TEST_PASSWORD)
        self.assertNotIn("unique_id", result["data"])

    async def test_closing_the_failure_screen_after_writes_saves_the_password(self) -> None:
        self.flow.hass.config_entries.flow = MagicMock()
        self.flow.hass.config_entries.flow.async_init = AsyncMock()
        self.fail_on[REV1_BEACON_UUID] = BleakError("refused")
        self.wait.side_effect = [None, TimeoutError]
        result = await _commission(self.flow)
        self.assertEqual(result["menu"]["step_id"], "commission_failed")
        # The user closes the dialog on "Setup did not finish".
        self.flow.async_remove()
        for _ in range(5):
            await asyncio.sleep(0)
        init = self.flow.hass.config_entries.flow.async_init
        init.assert_awaited_once()
        self.assertEqual(init.await_args.kwargs["data"]["password"], TEST_PASSWORD)
        # Removing the flow again never sends a second save.
        self.flow.async_remove()
        for _ in range(5):
            await asyncio.sleep(0)
        init.assert_awaited_once()

    async def test_closing_the_failure_screen_of_a_tag_still_unset_saves_nothing(self) -> None:
        self.flow.hass.config_entries.flow = MagicMock()
        self.flow.hass.config_entries.flow.async_init = AsyncMock()
        self.fail_on[REV1_BEACON_UUID] = BleakError("refused")
        self.wait.side_effect = [None, TimeoutError]
        result = await _commission(self.flow)
        self.assertEqual(result["menu"]["step_id"], "commission_failed")
        # The newest advert says the tag is still not set up: no password to keep.
        self.last.return_value = _info({SBD: UNCOMMISSIONED})
        self.flow.async_remove()
        for _ in range(5):
            await asyncio.sleep(0)
        self.flow.hass.config_entries.flow.async_init.assert_not_awaited()

    async def test_closing_with_only_an_older_unset_advert_keeps_the_password(self) -> None:
        self.flow.hass.config_entries.flow = MagicMock()
        self.flow.hass.config_entries.flow.async_init = AsyncMock()
        self.fail_on[REV1_BEACON_UUID] = BleakError("refused")
        self.wait.side_effect = [None, TimeoutError]
        await _commission(self.flow)
        # The newest advert was heard before the writes ended, so the last
        # write may still have landed. Keep the password.
        self.last.return_value = bluetooth.BluetoothServiceInfoBleak(
            address=ADV_ADDRESS, manufacturer_data={SBD: UNCOMMISSIONED}, time=0.0
        )
        self.flow.async_remove()
        for _ in range(5):
            await asyncio.sleep(0)
        self.flow.hass.config_entries.flow.async_init.assert_awaited_once()

    async def test_closing_after_the_entry_exists_saves_nothing_more(self) -> None:
        self.flow.hass.config_entries.flow = MagicMock()
        self.flow.hass.config_entries.flow.async_init = AsyncMock()
        result = await _commission(self.flow)
        self.assertEqual(result["type"], "create_entry")
        self.flow.async_remove()
        for _ in range(5):
            await asyncio.sleep(0)
        self.flow.hass.config_entries.flow.async_init.assert_not_awaited()

    async def test_closing_before_any_write_saves_nothing(self) -> None:
        self.flow.hass.config_entries.flow = MagicMock()
        self.flow.hass.config_entries.flow.async_init = AsyncMock()
        self.wait.side_effect = TimeoutError
        result = await _commission(self.flow)
        self.assertEqual(result["menu"]["step_id"], "commission_failed")
        self.flow.async_remove()
        for _ in range(5):
            await asyncio.sleep(0)
        self.flow.hass.config_entries.flow.async_init.assert_not_awaited()

    async def test_import_fills_a_sensors_only_entry_but_never_replaces_a_password(
        self,
    ) -> None:
        data = {
            "address": ADV_ADDRESS,
            "pti": "FE0201",
            "password": TEST_PASSWORD,
            "beacon_uuid": str(uuid.UUID(int=1)),
            "unique_id": TAG_MAC,
            "title": "DEWALT tag BBAA",
        }
        bare = ha_stubs.ConfigEntry(data={"address": ADV_ADDRESS, "pti": "FE0201"}, unique_id=TAG_MAC)
        with self.assertRaises(ha_stubs.AbortFlow):
            await _flow([bare]).async_step_import(dict(data))
        self.assertEqual(bare.data["password"], TEST_PASSWORD)
        kept = ha_stubs.ConfigEntry(
            data={"address": ADV_ADDRESS, "pti": "FE0201", "password": "OLDPW001"},
            unique_id=TAG_MAC,
        )
        with self.assertRaises(ha_stubs.AbortFlow):
            await _flow([kept]).async_step_import(dict(data))
        self.assertEqual(kept.data["password"], "OLDPW001")

    async def test_sensors_only_after_failed_writes_keeps_the_password(self) -> None:
        self.fail_on[REV1_BEACON_UUID] = BleakError("refused")
        self.wait.side_effect = [None, TimeoutError]
        result = await _commission(self.flow)
        self.assertEqual(result["menu"]["menu_options"], ["commission", "passive_only"])
        result = await self.flow.async_step_passive_only()
        self.assertEqual(result["data"]["password"], TEST_PASSWORD)
        # Nothing heard since says whether the tag took it, so neither do we.
        self.assertEqual(result["description"], "commissioned_unconfirmed")
        self.assertEqual(result["description_placeholders"]["password"], TEST_PASSWORD)

    async def test_sensors_only_keeps_the_password_when_the_tag_says_it_is_not_set_up(self) -> None:
        self.fail_on[REV1_AUTH_PASSWORD_UUID] = BleakError("refused")
        self.wait.side_effect = [None, TimeoutError]
        await _commission(self.flow)
        self.last.return_value = _info({SBD: UNCOMMISSIONED})
        result = await self.flow.async_step_passive_only()
        self.assertEqual(result["description"], "commissioned_unconfirmed")
        self.assertEqual(result["data"]["password"], TEST_PASSWORD)

    def _replay_like_home_assistant(self, cached) -> None:
        """Offer the cached advert once, then nothing, as Home Assistant does."""
        self.last.side_effect = lambda *_a, **_k: cached[0]

        self.wait_cancelled = False

        async def _wait(_hass, wanted, _matcher, _mode, timeout):
            if not wanted(cached[0]):
                try:
                    await asyncio.sleep(timeout)
                except asyncio.CancelledError:
                    self.wait_cancelled = True
                    raise
                raise TimeoutError

        self.wait.side_effect = _wait

    async def test_old_button_hold_is_not_a_live_one(self) -> None:
        old = _info({SBD: BUTTON_HELD_FACTORY})
        old.time -= 120
        self._replay_like_home_assistant([old])
        with patch.object(config_flow, "COMMISSION_BUTTON_WAIT_SECONDS", 0.05):
            for _ in range(2):
                result = await _commission(self.flow)
                self.assertEqual(result["errors"], {"base": "no_button_press"})
        self.connect.assert_not_called()

    async def test_new_hold_after_an_old_one_is_seen_from_the_cache(self) -> None:
        # The new hold sends the same frame as the old one, so Home Assistant
        # updates its cache and does not call back.
        old = _info({SBD: BUTTON_HELD_FACTORY})
        old.time -= 120
        cached = [old]
        self._replay_like_home_assistant(cached)
        with (
            patch.object(config_flow, "COMMISSION_BUTTON_WAIT_SECONDS", 5),
            patch.object(config_flow, "BUTTON_CACHE_CHECK_SECONDS", 0.01),
        ):
            wait = asyncio.create_task(self.flow._async_wait_for_button())
            await asyncio.sleep(0.05)
            self.assertFalse(wait.done())
            cached[0] = _info({SBD: BUTTON_HELD_FACTORY})
            self.assertIsNone(await asyncio.wait_for(wait, 1))
            await asyncio.sleep(0)
        # The wait for a callback does not go on in the background.
        self.assertTrue(self.wait_cancelled)

    async def test_debug_log_tells_the_whole_commissioning_run(self) -> None:
        self.last.return_value = _info({SBD: UNCOMMISSIONED})
        with capture_integration_logs() as records:
            await _commission(self.flow)
        text = "\n".join(r.getMessage() for r in records)
        for part in (
            "Button hold heard",
            "last heard by Hall proxy",
            "through Garage proxy in",
            "acknowledged the password (c404)",
            "acknowledged the first pairing date (c403)",
            "acknowledged the beacon UUID (c408)",
            "acknowledged beacon control (c40b)",
            "acknowledged the set-up state (c402)",
            "acknowledged every commissioning write",
        ):
            self.assertIn(part, text)
        self.assertEqual(leaked(records, TEST_PASSWORD), [])
        self.assertNotIn(TEST_PASSWORD.encode().hex(), text)

    async def test_sensors_only_when_the_tag_says_it_is_set_up_after_all(self) -> None:
        self.fail_on[REV1_COMMISSION_UUID] = BleakError("no response")
        self.wait.side_effect = [None, TimeoutError]
        await _commission(self.flow)
        self.last.return_value = _info({SBD: COMMISSIONED})
        result = await self.flow.async_step_passive_only()
        self.assertEqual(result["description"], "commissioned")
        self.assertEqual(result["data"]["password"], TEST_PASSWORD)

    async def test_retry_that_reads_c402_as_set_up_shows_the_password(self) -> None:
        self.fail_on[REV1_COMMISSION_UUID] = BleakError("no response")
        self.wait.side_effect = [None, TimeoutError, None]
        await _commission(self.flow)
        self.writes.clear()
        # No advert says so, but the tag does when it is asked on the next try.
        self.c402 = b"\x01"
        result = await _commission(self.flow)
        self.assertEqual((result["type"], result["description"]), ("create_entry", "commissioned"))
        self.assertEqual(result["data"]["password"], TEST_PASSWORD)
        self.assertEqual(self.writes, [])

    def _record_saves(self) -> AsyncMock:
        self.flow.hass.config_entries.flow = MagicMock()
        init = self.flow.hass.config_entries.flow.async_init = AsyncMock()
        return init

    async def _start_writes_that_stall(self, char: str) -> dict:
        """Run the setup until the write of char hangs. Return the progress step."""

        async def _write(written, data, response=True):
            self.writes.append((written, bytes(data)))
            if written == char:
                await asyncio.Event().wait()

        self.client.write_gatt_char.side_effect = _write
        result = await self.flow.async_step_commission({})
        await result["progress_task"]
        await self.flow.async_step_wait_for_button()
        result = await self.flow.async_step_writing()
        for _ in range(30):
            await asyncio.sleep(0)
        self.assertEqual(self.writes[-1][0], char)
        return result

    async def test_stopping_during_the_writes_saves_the_password(self) -> None:
        for closed_first in (False, True):
            with self.subTest(closed_first=closed_first):
                self.flow = _flow()
                await _run(self.flow.async_step_bluetooth(_info({SBD: UNCOMMISSIONED})))
                init = self._record_saves()
                result = await self._start_writes_that_stall(REV1_BEACON_UUID)
                if closed_first:
                    result["progress_task"].cancel()
                    self.flow.async_remove()
                # Home Assistant cancels the write, then says it is stopping.
                self.flow._writer.cancel()
                self.flow.hass.stop()
                for _ in range(20):
                    await asyncio.sleep(0)
                init.assert_awaited_once()
                self.assertEqual(init.await_args.kwargs["data"]["password"], TEST_PASSWORD)
                # The saved entry removes this flow. Nothing is saved twice.
                self.flow.async_remove()
                await asyncio.sleep(0)
                init.assert_awaited_once()
                self.assertEqual(self.flow.hass.stop_listeners, [])

    async def test_stopping_before_the_dialog_asks_for_the_last_step_saves_the_password(
        self,
    ) -> None:
        # The writes are done, but the browser is gone and never goes on.
        init = self._record_saves()
        gate = asyncio.Event()

        async def _write(char, data, response=True):
            self.writes.append((char, bytes(data)))
            await gate.wait()

        self.client.write_gatt_char.side_effect = _write
        result = await self.flow.async_step_commission({})
        await result["progress_task"]
        await self.flow.async_step_wait_for_button()
        result = await self.flow.async_step_writing()
        self.assertEqual(result["type"], "progress")
        gate.set()
        await result["progress_task"]
        result = await self.flow.async_step_writing()
        self.assertEqual(result, {"type": "progress_done", "next_step_id": "finish"})
        self.assertFalse(self.flow._entry_created)
        self.flow.hass.stop()
        await asyncio.sleep(0)
        init.assert_awaited_once()
        self.assertEqual(init.await_args.kwargs["data"]["password"], TEST_PASSWORD)

    async def test_stopping_on_the_failure_screen_saves_the_password(self) -> None:
        init = self._record_saves()
        self.fail_on[REV1_COMMISSION_UUID] = BleakError("no response")
        self.wait.side_effect = [None, TimeoutError]
        result = await _commission(self.flow)
        self.assertEqual(result["menu"]["step_id"], "commission_failed")
        self.flow.hass.stop()
        await asyncio.sleep(0)
        init.assert_awaited_once()
        self.assertEqual(init.await_args.kwargs["data"]["password"], TEST_PASSWORD)

    async def test_stopping_during_a_retry_ignores_adverts_from_the_first_try(self) -> None:
        init = self._record_saves()
        self.fail_on[REV1_AUTH_PASSWORD_UUID] = BleakError("no response")
        self.wait.side_effect = [None, TimeoutError, None]
        await _commission(self.flow)
        # Heard between the two tries: the first one did not set the tag up.
        self.last.return_value = _info({SBD: UNCOMMISSIONED})
        await self._start_writes_that_stall(REV1_COMMISSION_UUID)
        # One listener for the whole flow, however many tries there were.
        self.assertEqual(len(self.flow.hass.stop_listeners), 1)
        self.flow.hass.stop()
        await asyncio.sleep(0)
        init.assert_awaited_once()
        self.flow._writer.cancel()

    async def test_stopping_before_any_write_or_after_the_entry_saves_nothing(self) -> None:
        init = self._record_saves()
        self.connect.side_effect = BleakError("boom")
        await _commission(self.flow)
        self.flow.hass.stop()
        self.connect.side_effect = None
        result = await _commission(self.flow)
        self.assertEqual(result["type"], "create_entry")
        self.assertEqual(len(self.flow.hass.stop_listeners), 1)
        self.flow.async_remove()
        # The finished flow no longer listens for the stop.
        self.assertEqual(self.flow.hass.stop_listeners, [])
        await asyncio.sleep(0)
        init.assert_not_awaited()

    async def test_form_first(self) -> None:
        result = await self.flow.async_step_commission()
        self.assertEqual(result["type"], "form")
        self.wait.assert_not_called()
        # Next starts the wait with a countdown that names the time limit.
        result = await self.flow.async_step_commission({})
        self.assertEqual(result["step_id"], "wait_for_button")
        self.assertEqual(result["description_placeholders"]["wait"], "30")
        await result["progress_task"]

    async def test_success_shows_password_once_in_created_entry(self) -> None:
        result = await _commission(self.flow)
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
        result = await _commission(self.flow)
        self.assertEqual(result, {"type": "abort", "reason": "already_commissioned"})
        self.assertEqual(self.writes, [])
        self.client.disconnect.assert_awaited_once()

    async def test_newest_advert_commissioned_aborts_before_waiting(self) -> None:
        # The menu came from an old discovery advert. The tag is commissioned now.
        self.last.return_value = _info({SBD: COMMISSIONED})
        result = await _commission(self.flow)
        self.assertEqual(result, {"type": "abort", "reason": "already_commissioned"})
        self.wait.assert_not_called()
        self.connect.assert_not_called()

    async def test_refused_c402_read_goes_on_from_the_advert(self) -> None:
        # Seen through an ESPHome proxy: the factory tag refuses the c402 read
        # (GATT error 8) and the link stays up. The button-held advert already
        # said "not commissioned", so the verified writes run.
        self.c402 = BleakError("Bluetooth GATT Error handle=13 error=8")
        result = await _commission(self.flow)
        self.assertEqual(result["type"], "create_entry")
        self.assertEqual(result["data"]["password"], TEST_PASSWORD)
        self.assertEqual(self.writes[0], (REV1_AUTH_PASSWORD_UUID, TEST_PASSWORD.encode()))
        self.assertEqual(self.writes[-1], (REV1_COMMISSION_UUID, b"\x01"))
        self.client.disconnect.assert_awaited_once()
        # Only the button hold was waited for. Nothing comes between
        # acknowledged writes and the entry that keeps the password.
        self.assertEqual(self.wait.await_count, 1)
        self.assertEqual(result["description"], "commissioned")

    async def test_c402_read_error_after_link_loss_writes_nothing(self) -> None:
        async def _drop(char):
            self.client.is_connected = False
            raise BleakError("disconnected")

        self.client.read_gatt_char.side_effect = _drop
        result = await _commission(self.flow)
        self.assertEqual(result["errors"], {"base": "status_unreadable"})
        self.assertEqual(self.writes, [])
        self.assertFalse(self.flow._writes_attempted)
        self.client.disconnect.assert_awaited_once()

    async def test_missing_c402_writes_nothing(self) -> None:
        self.c402 = BleakCharacteristicNotFoundError(REV1_COMMISSION_UUID)
        result = await _commission(self.flow)
        self.assertEqual(result["errors"], {"base": "status_unreadable"})
        # The service list may be an old cached one: the next try reads it anew.
        self.client.clear_cache.assert_awaited_once()
        self.assertEqual(self.writes, [])
        self.client.disconnect.assert_awaited_once()

    async def test_c402_read_timeout_writes_nothing(self) -> None:
        self.c402 = TimeoutError()
        result = await _commission(self.flow)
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
                result = await _commission(self.flow)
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
                result = await _commission(self.flow)
                self.assertEqual(result["errors"], {"base": "status_unreadable"})
                self.assertEqual(self.writes, [])
                self.client.disconnect.assert_awaited_once()

    async def test_lost_reply_on_final_write_is_confirmed_from_adverts(self) -> None:
        self.fail_on[REV1_COMMISSION_UUID] = BleakError("no response")
        result = await _commission(self.flow)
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
        result = await _commission(self.flow)
        self.assertEqual(result["errors"], {"base": "commission_failed"})
        first_beacon = next(d for c, d in self.writes if c == REV1_BEACON_UUID)
        self.writes.clear()
        result = await _commission(self.flow)
        self.assertEqual(result["type"], "create_entry")
        self.gen.assert_called_once()
        self.assertEqual(self.writes[0], (REV1_AUTH_PASSWORD_UUID, TEST_PASSWORD.encode()))
        self.assertEqual(result["data"]["beacon_uuid"], str(uuid.UUID(bytes=first_beacon)))

    async def test_retry_after_unconfirmed_failure_recovers_our_commission(self) -> None:
        self.fail_on[REV1_COMMISSION_UUID] = BleakError("no response")
        self.wait.side_effect = [None, TimeoutError]
        result = await _commission(self.flow)
        self.assertEqual(result["errors"], {"base": "commission_failed"})
        # The tag shows commissioned later. This flow wrote its password, so
        # the commission is ours and the password must be kept.
        self.last.return_value = _info({SBD: COMMISSIONED})
        self.connect.reset_mock()
        result = await _commission(self.flow)
        self.assertEqual(result["type"], "create_entry")
        self.assertEqual(result["data"]["password"], TEST_PASSWORD)
        self.connect.assert_not_called()

    async def test_stalled_session_is_capped(self) -> None:
        async def _stall(char, data, response=True):
            await asyncio.sleep(5)

        self.client.write_gatt_char.side_effect = _stall
        self.wait.side_effect = [None, TimeoutError]
        with patch.object(config_flow, "GATT_SESSION_TIMEOUT_SECONDS", 0.05):
            result = await asyncio.wait_for(_commission(self.flow), 2)
        self.assertEqual(result["errors"], {"base": "commission_failed"})
        self.client.disconnect.assert_awaited_once()

    async def test_no_button_press(self) -> None:
        self.wait.side_effect = TimeoutError
        result = await _commission(self.flow)
        self.assertEqual(result["errors"], {"base": "no_button_press"})
        self.connect.assert_not_called()

    async def test_not_connectable(self) -> None:
        with patch.object(bluetooth, "async_ble_device_from_address", MagicMock(return_value=None)):
            result = await _commission(self.flow)
        self.assertEqual(result["errors"], {"base": "not_connectable"})

    async def test_cannot_connect(self) -> None:
        self.connect.side_effect = BleakError("boom")
        with capture_integration_logs() as records:
            result = await _commission(self.flow)
        self.assertEqual(result["errors"], {"base": "cannot_connect"})
        self.assertTrue(any("boom" in r.getMessage() for r in records))

    async def test_write_refused_still_disconnects(self) -> None:
        self.fail_on[REV1_AUTH_PASSWORD_UUID] = BleakError("refused")
        self.wait.side_effect = [None, TimeoutError]
        result = await _commission(self.flow)
        self.assertEqual(result["errors"], {"base": "commission_failed"})
        self.client.disconnect.assert_awaited_once()

    async def test_password_never_in_logs_or_errors(self) -> None:
        self.fail_on[REV1_BEACON_UUID] = BleakError("refused")
        self.wait.side_effect = [None, TimeoutError]
        with capture_integration_logs() as records:
            result = await _commission(self.flow)
            # A refused c402 read logs the error and a traceback.
            self.c402 = BleakError("Bluetooth GATT Error handle=13 error=8")
            self.fail_on[REV1_BEACON_UUID] = BleakError("refused")
            self.wait.side_effect = [None, TimeoutError]
            await _commission(self.flow)
            self.connect.side_effect = BleakError("boom")
            self.wait.side_effect = None
            await _commission(self.flow)
        self.assertTrue(records)
        self.assertEqual(leaked(records, TEST_PASSWORD), [])
        self.assertNotIn(TEST_PASSWORD, repr(result))


class TestOptionsFlow(unittest.IsolatedAsyncioTestCase):
    def _options(self, data):
        entry = ha_stubs.ConfigEntry(data={"pti": "FE0201", **data}, unique_id=TAG_MAC)
        flow = DewaltToolConnectOptionsFlow()
        flow.hass = ha_stubs.FakeHass([entry])
        flow.config_entry = entry
        return flow, entry

    async def test_factory(self) -> None:
        entry = ha_stubs.ConfigEntry(data={}, unique_id=TAG_MAC)
        self.assertIsInstance(
            DewaltToolConnectConfigFlow.async_get_options_flow(entry), DewaltToolConnectOptionsFlow
        )

    async def test_menu_never_shows_password(self) -> None:
        flow, _ = self._options({"address": ADV_ADDRESS, "password": TEST_PASSWORD})
        result = await flow.async_step_init()
        self.assertEqual(result["menu_options"], ["change_password", "remove_password"])
        self.assertNotIn(TEST_PASSWORD, repr(result))
        result = await flow.async_step_change_password()
        self.assertNotIn(TEST_PASSWORD, repr(result))

    async def test_no_remove_without_password(self) -> None:
        flow, _ = self._options({"address": ADV_ADDRESS})
        result = await flow.async_step_init()
        self.assertEqual(result["menu_options"], ["change_password"])

    async def test_passive_model_has_no_options(self) -> None:
        flow, _ = self._options({"address": ADV_ADDRESS, "pti": "FD0301"})
        result = await flow.async_step_init()
        self.assertEqual(result, {"type": "abort", "reason": "no_options"})

    async def test_set_password(self) -> None:
        flow, entry = self._options({"address": ADV_ADDRESS})
        result = await flow.async_step_change_password({"password": " testpw01 "})
        self.assertEqual(result["type"], "create_entry")
        self.assertEqual(entry.data["password"], TEST_PASSWORD)

    async def test_invalid_password(self) -> None:
        flow, entry = self._options({"address": ADV_ADDRESS, "password": TEST_PASSWORD})
        result = await flow.async_step_change_password({"password": "BAD"})
        self.assertEqual(result["errors"], {"password": "invalid_password"})
        self.assertEqual(entry.data["password"], TEST_PASSWORD)

    async def test_remove_asks_first_then_removes(self) -> None:
        flow, entry = self._options({"address": ADV_ADDRESS, "password": TEST_PASSWORD})
        result = await flow.async_step_remove_password()
        self.assertEqual(result["type"], "form")
        self.assertEqual(entry.data["password"], TEST_PASSWORD)
        await flow.async_step_remove_password({})
        self.assertNotIn("password", entry.data)
        # The Find it button goes away, so the entry reloads.
        self.assertEqual(flow.hass.config_entries.reloads, [entry.entry_id])

    async def test_reload_only_when_password_presence_changes(self) -> None:
        flow, entry = self._options({"address": ADV_ADDRESS, "password": TEST_PASSWORD})
        await flow.async_step_change_password({"password": "NEWPW002"})
        self.assertEqual(entry.data["password"], "NEWPW002")
        self.assertEqual(flow.hass.config_entries.reloads, [])
        flow, entry = self._options({"address": ADV_ADDRESS})
        await flow.async_step_change_password({"password": TEST_PASSWORD})
        self.assertEqual(flow.hass.config_entries.reloads, [entry.entry_id])


class TestReauthAndReconfigure(unittest.IsolatedAsyncioTestCase):
    def _flow(self, source, data):
        entry = ha_stubs.ConfigEntry(data={"pti": "FE0201", **data}, unique_id=TAG_MAC)
        flow = _flow([entry])
        flow.context.update(source=source, entry_id=entry.entry_id)
        return flow, entry

    async def test_reauth_saves_new_password(self) -> None:
        flow, entry = self._flow("reauth", {"address": ADV_ADDRESS, "password": "OLDPW001"})
        result = await flow.async_step_reauth(entry.data)
        self.assertEqual((result["type"], result["step_id"]), ("form", "reauth_confirm"))
        self.assertNotIn("OLDPW001", repr(result))
        result = await flow.async_step_reauth_confirm({"password": "bad"})
        self.assertEqual(result["errors"], {"password": "invalid_password"})
        result = await flow.async_step_reauth_confirm({"password": "testpw01"})
        self.assertEqual(result, {"type": "abort", "reason": "reauth_successful"})
        self.assertEqual(entry.data["password"], TEST_PASSWORD)

    async def test_reconfigure_saves_password(self) -> None:
        flow, entry = self._flow("reconfigure", {"address": ADV_ADDRESS})
        result = await flow.async_step_reconfigure()
        self.assertEqual(result["step_id"], "reconfigure")
        result = await flow.async_step_reconfigure({"password": TEST_PASSWORD})
        self.assertEqual(result["reason"], "reconfigure_successful")
        self.assertEqual(entry.data["password"], TEST_PASSWORD)
        self.assertEqual(entry.data["address"], ADV_ADDRESS)

    async def test_reconfigure_passive_model(self) -> None:
        flow, _ = self._flow("reconfigure", {"address": ADV_ADDRESS, "pti": "FD0301"})
        result = await flow.async_step_reconfigure()
        self.assertEqual(result, {"type": "abort", "reason": "no_password_needed"})


if __name__ == "__main__":
    unittest.main()


class TestAddCard(TestCommission):
    """The optional card question: asked once, never after a password write."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.flow.context["source"] = "bluetooth"
        self.asked = AsyncMock(return_value=[("wall", "Wall"), ("lovelace", "Home")])
        p = patch.object(config_flow, "async_dashboard_choices", self.asked)
        p.start()
        self.addCleanup(p.stop)

    async def test_asked_before_the_button_hold_and_password_shown_once(self) -> None:
        result = await self.flow.async_step_commission()
        self.assertEqual((result["type"], result["step_id"]), ("form", "add_card"))
        (key,) = result["data_schema"].schema
        self.assertEqual(key.default(), "lovelace")
        self.wait.assert_not_called()
        self.assertFalse(self.flow._writes_attempted)
        result = await self.flow.async_step_add_card({"dashboard": "wall"})
        self.assertEqual((result["type"], result["step_id"]), ("form", "commission"))
        result = await _commission(self.flow)
        self.assertEqual(result["type"], "create_entry")
        self.assertEqual(result["description"], "commissioned")
        self.assertEqual(result["data"]["password"], TEST_PASSWORD)
        self.assertNotIn("dashboard", result["data"])
        self.assertEqual(self.flow._card_dashboard, "wall")
        self.asked.assert_awaited_once()

    async def test_no_form_between_a_write_and_the_entry(self) -> None:
        # The question was never asked (no dashboard at first), then writes fail.
        self.asked.return_value = []
        self.client.write_gatt_char.side_effect = BleakError("gone")
        result = await _commission(self.flow)
        self.assertTrue(self.flow._writes_attempted)
        self.asked.return_value = [("wall", "Wall")]
        self.flow._card_choices = None  # even if a dashboard appears now
        result = await self.flow.async_step_passive_only()
        self.assertEqual(result["type"], "create_entry")
        self.assertEqual(result["description"], "commissioned_unconfirmed")
        self.assertIsNone(await self.flow._async_ask_card("commission"))

    async def test_retry_does_not_ask_again(self) -> None:
        await self.flow.async_step_commission()
        await self.flow.async_step_add_card({"dashboard": "not_now"})
        result = await self.flow.async_step_commission()
        self.assertEqual(result["step_id"], "commission")
        self.asked.assert_awaited_once()

    async def test_reauth_reconfigure_and_import_never_ask(self) -> None:
        for source in ("reauth", "reconfigure", "import"):
            self.flow.context["source"] = source
            self.flow._card_choices = None
            self.assertIsNone(await self.flow._async_ask_card("commission"))
        self.asked.assert_not_awaited()

    async def test_hook_never_raises(self) -> None:
        async def boom(*_a):
            raise RuntimeError("anything")

        self.flow._card_dashboard = "wall"
        result = {"type": "create_entry", "description": "commissioned"}
        with patch.object(config_flow, "async_finish_card", boom):
            self.assertIs(await self.flow.async_on_create_entry(result), result)


class TestAddCardPasswordPaths(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.flow = _flow()
        await _run(self.flow.async_step_bluetooth(_info({SBD: COMMISSIONED})))
        self.flow.context["source"] = "bluetooth"
        p = patch.object(config_flow, "async_dashboard_choices", AsyncMock(return_value=[("wall", "Wall")]))
        p.start()
        self.addCleanup(p.stop)

    async def test_password_path_asks_first_then_creates(self) -> None:
        result = await self.flow.async_step_password()
        self.assertEqual(result["step_id"], "add_card")
        result = await self.flow.async_step_add_card({"dashboard": "wall"})
        self.assertEqual(result["step_id"], "password")
        result = await self.flow.async_step_password({"password": TEST_PASSWORD})
        self.assertEqual((result["type"], result["description"]), ("create_entry", "ready"))

    async def test_passive_path_asks_then_creates(self) -> None:
        result = await self.flow.async_step_passive_only()
        self.assertEqual(result["step_id"], "add_card")
        result = await self.flow.async_step_add_card({"dashboard": "not_now"})
        self.assertEqual((result["type"], result["description"]), ("create_entry", "ready_passive"))
