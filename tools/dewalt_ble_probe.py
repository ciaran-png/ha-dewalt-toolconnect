#!/usr/bin/env python3
"""Local BLE scanner and GATT tool for DEWALT Tool Connect (0x00FE / DCE041).

Usage:
    python3 tools/dewalt_ble_probe.py scan [--duration 120] [--all]
    python3 tools/dewalt_ble_probe.py gatt <ADDRESS_OR_UUID>
    python3 tools/dewalt_ble_probe.py commission [--ask-password] [--password-out PATH] [--wait 90]
    python3 tools/dewalt_ble_probe.py identify [--password-file PATH] [--seconds 10] [--wait 30]
    python3 tools/dewalt_ble_probe.py unpair [--password-file PATH] [--wait 30]

commission, identify and unpair WRITE to the tag. The owner password never
goes on the command line, so it stays out of shell history. identify and
unpair read it from the password file (default: .local-tag.json in the repo
root, which is gitignored) or prompt for it. commission generates one unless
--ask-password is given, saves it to --password-out (default .local-tag.json)
before the first write, and never prints it. commission refuses to run if
that file already exists, so it can never overwrite a saved password.

gatt only lists services and characteristics. It reads a short allowlist of
non-secret values and subscribes to nothing.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import getpass
import json
import os
import sys
import uuid
from pathlib import Path
from typing import Any

from bleak import BleakClient, BleakScanner
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# The integration package __init__ imports Home Assistant, which this Mac tool
# does not have. Register the package as a bare namespace so parser.py and
# gatt.py load on their own without running __init__.
_PKG = "custom_components.dewalt_toolconnect"
if _PKG not in sys.modules:
    import types

    _pkg_module = types.ModuleType(_PKG)
    _pkg_module.__path__ = [str(REPO_ROOT / "custom_components" / "dewalt_toolconnect")]
    sys.modules[_PKG] = _pkg_module

from custom_components.dewalt_toolconnect.gatt import (  # noqa: E402
    commission_tag_rev1,
    generate_owner_password,
    identify_tag_rev1,
    read_commissioned_rev1,
    unpair_tag_rev1,
    validate_owner_password,
)
from custom_components.dewalt_toolconnect.parser import (  # noqa: E402
    REV1_COMMISSION_UUID,
    SBD_COMPANY_ID,
    TOOL_CONNECT_SERVICE_UUID,
    ToolConnectAdvertisement,
    decode_manufacturer_payload,
)

# The only characteristics `gatt` reads. Nothing outside this list is read,
# written or subscribed to.
GATT_READ_ALLOWLIST = {
    REV1_COMMISSION_UUID: "commissioned state (01 commissioned, 00 unpaired)",
    "00002a19-0000-1000-8000-00805f9b34fb": "battery level",
    "00002a24-0000-1000-8000-00805f9b34fb": "model number",
    "00002a26-0000-1000-8000-00805f9b34fb": "firmware revision",
    "00002a27-0000-1000-8000-00805f9b34fb": "hardware revision",
}


def _ts() -> str:
    return dt.datetime.now().strftime("%H:%M:%S.%f")[:-3]


async def cmd_scan(duration: int, show_all: bool, out_file: Path | None) -> None:
    seen: dict[str, dict[str, Any]] = {}
    log_fp = out_file.open("a", encoding="utf-8") if out_file else None

    def callback(device: BLEDevice, adv: AdvertisementData) -> None:
        name = adv.local_name or device.name or ""
        is_sbd = (
            SBD_COMPANY_ID in adv.manufacturer_data
            or any(k in name.lower() for k in ("dewalt", "dce", "tool", "sbd"))
        )
        if not show_all and not is_sbd:
            return

        mfg = {f"0x{k:04X}": v.hex() for k, v in adv.manufacturer_data.items()}
        svc_data = {k: v.hex() for k, v in adv.service_data.items()}
        snap = {
            "name": name,
            "mfg": mfg,
            "svc_uuids": sorted(adv.service_uuids),
            "svc_data": svc_data,
        }
        prev = seen.get(device.address)
        if prev != snap:
            seen[device.address] = snap
            tag = "[DEWALT/0x00FE]" if is_sbd else "[OTHER]"
            decoded = (
                decode_manufacturer_payload(SBD_COMPANY_ID, adv.manufacturer_data[SBD_COMPANY_ID])
                if SBD_COMPANY_ID in adv.manufacturer_data
                else None
            )
            extra = f" decoded={decoded}" if decoded else ""
            print(
                f"[{_ts()}] {tag} {device.address} RSSI={adv.rssi:4d} "
                f"name={name!r} mfg={mfg} uuids={snap['svc_uuids']} svc_data={svc_data}{extra}",
                flush=True,
            )
            if log_fp:
                log_fp.write(
                    json.dumps({"ts": _ts(), "address": device.address, "rssi": adv.rssi, **snap})
                    + "\n"
                )
                log_fp.flush()

    mode = "ALL BLE devices" if show_all else "Stanley Black & Decker (0x00FE) / DEWALT"
    print(f"[{_ts()}] Scanning {mode} for {duration}s... Hold DCE041 button 3-5s to wake.")
    async with BleakScanner(detection_callback=callback):
        await asyncio.sleep(duration)
    if log_fp:
        log_fp.close()


async def cmd_gatt(address: str) -> None:
    print(f"[{_ts()}] Connecting (read-only) to {address}...")
    async with BleakClient(address, timeout=20.0) as client:
        print(f"[{_ts()}] Connected: {client.is_connected}, MTU={client.mtu_size}")
        for svc in client.services:
            print(f"\n[SERVICE] {svc.uuid} ({svc.description})")
            for ch in svc.characteristics:
                props = ",".join(ch.properties)
                val_repr = ""
                label = GATT_READ_ALLOWLIST.get(ch.uuid.lower())
                if label and "read" in ch.properties:
                    try:
                        raw = bytes(await client.read_gatt_char(ch.uuid))
                        ascii_preview = "".join(chr(b) if 32 <= b < 127 else "." for b in raw)
                        val_repr = f" -> {label}: hex={raw.hex()} ascii={ascii_preview!r}"
                    except Exception as err:
                        val_repr = f" -> read err: {type(err).__name__}"
                print(f"  [CHAR] {ch.uuid} props=[{props}] ({ch.description}){val_repr}")


async def _wait_for_tag(
    timeout_sec: int, require_button: bool = False
) -> tuple[BLEDevice, ToolConnectAdvertisement | None]:
    found: asyncio.Future[tuple[BLEDevice, ToolConnectAdvertisement | None]] = (
        asyncio.get_running_loop().create_future()
    )

    def _cb(device: BLEDevice, adv: AdvertisementData) -> None:
        if found.done():
            return
        raw = adv.manufacturer_data.get(SBD_COMPANY_ID)
        if raw is None and TOOL_CONNECT_SERVICE_UUID not in adv.service_uuids:
            return
        decoded = decode_manufacturer_payload(SBD_COMPANY_ID, raw) if raw else None
        # Commissioning needs a held button on a tag that is NOT commissioned.
        if require_button and (
            decoded is None or not decoded.is_button_pressed or decoded.is_commissioned
        ):
            return
        print(f"[{_ts()}] Matched tag {device.address} RSSI={adv.rssi} decoded={decoded}", flush=True)
        found.set_result((device, decoded))

    mode = "button-held (0x40)" if require_button else "next 0x00FE/0xFACE"
    print(f"[{_ts()}] Waiting up to {timeout_sec}s for {mode} advertisement...", flush=True)
    async with BleakScanner(detection_callback=_cb):
        return await asyncio.wait_for(found, timeout=timeout_sec)


def _save_tag_file(path: Path, record: dict[str, Any]) -> None:
    """Write the tag record (with the password) to a file only the user can read."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fp:
        json.dump(record, fp, indent=2)
        fp.write("\n")


async def cmd_commission(password: str | None, password_out: Path, wait_sec: int) -> None:
    if password_out.exists():
        # It may hold the only copy of another tag's password.
        sys.exit(f"Refusing to run: {password_out} already exists. Move it or pass --password-out.")
    pwd = password or generate_owner_password()
    validate_owner_password(pwd)
    beacon = uuid.uuid4()
    print(f"[{_ts()}] Hold the DCE041 button for 5 to 6 s, then let go, to enter pairing mode.")
    dev, decoded = await _wait_for_tag(wait_sec, require_button=True)
    async with BleakClient(dev, timeout=25.0) as client:
        # Same guard as the integration: read c402 first, write only on exactly 00.
        state = await read_commissioned_rev1(client)
        if state is None:
            sys.exit("Could not tell whether the tag is commissioned. Nothing was written.")
        if state:
            sys.exit("The tag reports it is already commissioned. Nothing was written.")
        record: dict[str, Any] = {
            "mac": decoded.embedded_mac if decoded else None,
            "cb_uuid": dev.address,
            "beacon_uuid": str(beacon),
            "password": pwd,
            "commissioned_at": None,
        }
        # Save before the first write, so a failed session never loses the password.
        _save_tag_file(password_out, record)
        await commission_tag_rev1(client, pwd, beacon_uuid=beacon)
        record["commissioned_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        _save_tag_file(password_out, record)
    print(f"[{_ts()}] Commissioned. The owner password and beacon UUID are saved in {password_out}.")


async def cmd_identify(password: str, seconds: int, wait_sec: int) -> None:
    dev, _ = await _wait_for_tag(wait_sec, require_button=False)
    async with BleakClient(dev, timeout=20.0) as client:
        await identify_tag_rev1(client, password, seconds=seconds)
        print(f"[{_ts()}] Identify sent ({seconds}s blue LED blink).")


async def cmd_unpair(password: str, wait_sec: int) -> None:
    dev, _ = await _wait_for_tag(wait_sec, require_button=False)
    async with BleakClient(dev, timeout=20.0) as client:
        await unpair_tag_rev1(client, password)
        print(f"[{_ts()}] Unpaired cleanly; tag returned to factory shelf-sleep.")


DEFAULT_PASSWORD_FILE = REPO_ROOT / ".local-tag.json"


def _password_from_file_or_prompt(path: Path) -> str:
    """Read the owner password from a JSON file by path, else prompt for it."""
    if path.is_file():
        try:
            value = json.loads(path.read_text(encoding="utf-8")).get("password")
        except (OSError, ValueError, AttributeError):
            value = None
        if isinstance(value, str) and value:
            return value.strip().upper()
    return getpass.getpass("Owner password (8 characters, A-Z and 0-9): ").strip().upper()


def main() -> None:
    parser = argparse.ArgumentParser(description="DEWALT Tool Connect BLE probe")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser("scan")
    p_scan.add_argument("--duration", type=int, default=120)
    p_scan.add_argument("--all", action="store_true", help="Show non-0x00FE devices too")
    p_scan.add_argument("--out", type=Path, default=None)

    p_gatt = sub.add_parser("gatt")
    p_gatt.add_argument("address", type=str)

    p_comm = sub.add_parser("commission")
    p_comm.add_argument("--ask-password", action="store_true", help="Type the owner password instead of generating one")
    p_comm.add_argument(
        "--password-out",
        type=Path,
        default=DEFAULT_PASSWORD_FILE,
        help="Where to save the password. Must not exist yet.",
    )
    p_comm.add_argument("--wait", type=int, default=90)

    p_ident = sub.add_parser("identify")
    p_ident.add_argument("--password-file", type=Path, default=DEFAULT_PASSWORD_FILE)
    p_ident.add_argument("--seconds", type=int, default=10)
    p_ident.add_argument("--wait", type=int, default=30)

    p_unpair = sub.add_parser("unpair")
    p_unpair.add_argument("--password-file", type=Path, default=DEFAULT_PASSWORD_FILE)
    p_unpair.add_argument("--wait", type=int, default=30)

    args = parser.parse_args()
    if args.cmd == "scan":
        asyncio.run(cmd_scan(args.duration, args.all, args.out))
    elif args.cmd == "gatt":
        asyncio.run(cmd_gatt(args.address))
    elif args.cmd == "commission":
        password = (
            getpass.getpass("Owner password (8 characters, A-Z and 0-9): ").strip().upper()
            if args.ask_password
            else None
        )
        asyncio.run(cmd_commission(password, args.password_out, args.wait))
    elif args.cmd == "identify":
        asyncio.run(
            cmd_identify(_password_from_file_or_prompt(args.password_file), args.seconds, args.wait)
        )
    elif args.cmd == "unpair":
        asyncio.run(cmd_unpair(_password_from_file_or_prompt(args.password_file), args.wait))


if __name__ == "__main__":
    main()
