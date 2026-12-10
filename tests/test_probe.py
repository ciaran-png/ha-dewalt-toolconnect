"""Tests for the write guards in tools/dewalt_ble_probe.py. Mocks only, no radio."""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import ha_stubs

ha_stubs.install()

from common import TAG_MAC, UNCOMMISSIONED  # noqa: E402

from custom_components.dewalt_toolconnect.parser import (  # noqa: E402
    REV1_AUTH_RESULT_UUID,
    REV1_COMMISSION_UUID,
    decode_manufacturer_payload,
)

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("dewalt_ble_probe", ROOT / "tools" / "dewalt_ble_probe.py")
probe = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(probe)

C406 = REV1_COMMISSION_UUID[:-3] + "406"


def _char(uuid: str, props: list[str]) -> MagicMock:
    ch = MagicMock()
    ch.uuid = uuid
    ch.properties = props
    ch.description = "x"
    return ch


class _Client:
    """Async context manager stand-in for BleakClient."""

    def __init__(self, c402: bytes = b"\x00") -> None:
        self.read_gatt_char = AsyncMock(return_value=c402)
        self.write_gatt_char = AsyncMock()
        self.start_notify = AsyncMock()
        self.is_connected = True
        self.mtu_size = 23
        svc = MagicMock()
        svc.uuid = "svc"
        svc.description = "svc"
        svc.characteristics = [
            _char(REV1_COMMISSION_UUID, ["read", "write"]),
            _char(REV1_AUTH_RESULT_UUID, ["read"]),
            _char(C406, ["read", "write", "notify"]),
            _char("00002a25-0000-1000-8000-00805f9b34fb", ["read"]),  # serial number
        ]
        self.services = [svc]

    async def __aenter__(self) -> _Client:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None


class TestProbeGuards(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.out = self.tmp / "tag.json"
        device = MagicMock()
        device.address = "AA:BB:CC:DD:EE:FF"
        decoded = decode_manufacturer_payload(0x00FE, UNCOMMISSIONED)
        self.wait = AsyncMock(return_value=(device, decoded))
        for p in (patch.object(probe, "_wait_for_tag", self.wait), patch("builtins.print")):
            p.start()
            self.addCleanup(p.stop)

    def _use(self, client: _Client) -> None:
        p = patch.object(probe, "BleakClient", MagicMock(return_value=client))
        p.start()
        self.addCleanup(p.stop)

    async def test_gatt_reads_only_the_allowlist_and_subscribes_to_nothing(self) -> None:
        client = _Client()
        self._use(client)
        await probe.cmd_gatt("AA:BB:CC:DD:EE:FF")
        read = [c.args[0] for c in client.read_gatt_char.await_args_list]
        self.assertEqual(read, [REV1_COMMISSION_UUID])
        client.start_notify.assert_not_awaited()
        client.write_gatt_char.assert_not_awaited()

    async def test_commission_refuses_to_overwrite_an_existing_file(self) -> None:
        self.out.write_text('{"password": "KEEPME01"}')
        client = _Client()
        self._use(client)
        with self.assertRaises(SystemExit):
            await probe.cmd_commission(None, self.out, 1)
        self.assertEqual(json.loads(self.out.read_text())["password"], "KEEPME01")
        self.wait.assert_not_awaited()
        client.write_gatt_char.assert_not_awaited()

    async def test_commission_writes_nothing_unless_c402_is_exactly_00(self) -> None:
        for value in (b"\x01", b"", b"\x02"):
            with self.subTest(value=value):
                client = _Client(c402=value)
                self._use(client)
                with self.assertRaises(SystemExit):
                    await probe.cmd_commission(None, self.out, 1)
                client.write_gatt_char.assert_not_awaited()
                self.assertFalse(self.out.exists())

    async def test_commission_saves_password_privately_and_never_prints_it(self) -> None:
        client = _Client()
        self._use(client)
        with patch.object(probe, "generate_owner_password", return_value="TESTPW01"), patch(
            "builtins.print"
        ) as printed:
            await probe.cmd_commission(None, self.out, 1)
        record = json.loads(self.out.read_text())
        self.assertEqual(record["password"], "TESTPW01")
        self.assertEqual(record["mac"], TAG_MAC)
        self.assertIsNotNone(record["commissioned_at"])
        self.assertEqual(stat.S_IMODE(os.stat(self.out).st_mode), 0o600)
        written = [c.args[0] for c in client.write_gatt_char.await_args_list]
        self.assertEqual(written[-1], REV1_COMMISSION_UUID)
        self.assertFalse(any("TESTPW01" in str(c) for c in printed.call_args_list))


if __name__ == "__main__":
    unittest.main()
