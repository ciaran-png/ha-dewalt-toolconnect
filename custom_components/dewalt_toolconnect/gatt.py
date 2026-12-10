"""Local zero-cloud GATT operations for DEWALT Tool Connect tags (DCE041)."""

from __future__ import annotations

import asyncio
import logging
import secrets
import string
import struct
import time
import uuid

from bleak import BleakClient
from bleak.exc import BleakError

from .parser import (
    REV1_AUTH_PASSWORD_UUID,
    REV1_AUTH_RESULT_UUID,
    REV1_BEACON_CONTROL_UUID,
    REV1_BEACON_UUID,
    REV1_COMMISSION_UUID,
    REV1_FIRST_PAIRING_DATE_UUID,
    REV1_PAIRING_CONTROL_UUID,
    REV1_TAG_IDENTIFY_CHAR_UUID,
    TAG_IDENTIFY_CHAR_UUID,
)

_LOGGER = logging.getLogger(__name__)

PASSWORD_ALPHABET = string.ascii_uppercase + string.digits
PASSWORD_LENGTH = 8
BEACON_CONTROL_ENABLE = b"\x01\xff\x01"
AUTH_RESULT_READ_TIMEOUT_SECONDS = 3


def generate_owner_password() -> str:
    """Generate a random 8-character alphanumeric owner password ([A-Z0-9]{8})."""
    return "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(PASSWORD_LENGTH))


def validate_owner_password(password: str) -> bytes:
    """Validate and encode an 8-character ASCII owner password."""
    if len(password) != PASSWORD_LENGTH or any(c not in PASSWORD_ALPHABET for c in password):
        raise ValueError("Owner password must be exactly 8 uppercase alphanumeric characters ([A-Z0-9]{8}).")
    return password.encode("ascii")


def encode_identify_duration(seconds: int = 10) -> bytes:
    """Encode Identify LED blink duration in uint16 little-endian seconds."""
    if not 1 <= seconds <= 60:
        raise ValueError("Identify blink duration must be between 1 and 60 seconds.")
    return struct.pack("<H", seconds)


async def commission_tag_rev1(
    client: BleakClient,
    owner_password: str,
    beacon_uuid: uuid.UUID | None = None,
    epoch_seconds: int | None = None,
) -> uuid.UUID:
    """Commission an unpaired DCE041 (Rev 1) tag locally without cloud access.

    Precondition: The user must be physically holding the tag's button so it
    advertises `is_button_pressed = True` (`0x40`) and accepts OS BLE bonding.
    """
    pwd_bytes = validate_owner_password(owner_password)
    assigned_beacon = beacon_uuid or uuid.uuid4()
    ts = int(time.time()) if epoch_seconds is None else epoch_seconds

    await client.write_gatt_char(REV1_AUTH_PASSWORD_UUID, pwd_bytes, response=True)
    try:
        existing_date = bytes(await client.read_gatt_char(REV1_FIRST_PAIRING_DATE_UUID))
    except Exception:
        existing_date = b""
    if not any(existing_date):
        await client.write_gatt_char(REV1_FIRST_PAIRING_DATE_UUID, struct.pack("<I", ts), response=True)

    await client.write_gatt_char(REV1_BEACON_UUID, assigned_beacon.bytes, response=True)
    await client.write_gatt_char(REV1_BEACON_CONTROL_UUID, BEACON_CONTROL_ENABLE, response=True)
    await client.write_gatt_char(REV1_COMMISSION_UUID, b"\x01", response=True)
    return assigned_beacon


async def read_commissioned_rev1(client: BleakClient) -> bool | None:
    """Read c402 and report the tag's commissioned state.

    docs/02 section 3 lists c402 as readable: 01 commissioned, 00 unpaired.
    Returns True for exactly 01, False for exactly 00, and None for anything
    else (an empty or unexpected value). None means the state is unknown and
    the caller must not write. Read errors propagate; the config flow
    treats a refused read on a live link as "not commissioned" only because
    the advert that opened the session already said so.
    """
    value = bytes(await client.read_gatt_char(REV1_COMMISSION_UUID))
    if value == b"\x01":
        return True
    if value == b"\x00":
        return False
    return None


async def _log_auth_result(client: BleakClient) -> None:
    """Read c405 after a password write and log it at debug level.

    The meaning of c405 is not documented in docs/02, so nothing branches on
    it. It runs after the verified writes and has its own short time limit,
    so a failed or stalled read never stops Identify. The password is never
    logged. An outer timeout arrives here as a cancellation, which is not
    caught.
    """
    try:
        async with asyncio.timeout(AUTH_RESULT_READ_TIMEOUT_SECONDS):
            result = bytes(await client.read_gatt_char(REV1_AUTH_RESULT_UUID))
    except (BleakError, TimeoutError):
        _LOGGER.debug("authentication_result (c405) could not be read")
        return
    _LOGGER.debug("authentication_result (c405) after password write: %s", result.hex())


async def identify_tag_rev1(client: BleakClient, owner_password: str, seconds: int = 10) -> None:
    """Blink the blue Identify LED on a commissioned DCE041 tag."""
    pwd_bytes = validate_owner_password(owner_password)
    payload = encode_identify_duration(seconds)

    await client.write_gatt_char(REV1_PAIRING_CONTROL_UUID, b"\x01", response=True)
    await client.write_gatt_char(REV1_AUTH_PASSWORD_UUID, pwd_bytes, response=True)

    char_uuids = {ch.uuid.lower() for svc in client.services for ch in svc.characteristics}
    target = REV1_TAG_IDENTIFY_CHAR_UUID if REV1_TAG_IDENTIFY_CHAR_UUID in char_uuids else TAG_IDENTIFY_CHAR_UUID
    await client.write_gatt_char(target, payload, response=True)
    # Diagnostics only, after the verified sequence has been sent.
    await _log_auth_result(client)


async def unpair_tag_rev1(client: BleakClient, owner_password: str) -> None:
    """Factory-unpair a commissioned DCE041 tag (returns tag to shelf-sleep)."""
    pwd_bytes = validate_owner_password(owner_password)
    await client.write_gatt_char(REV1_AUTH_PASSWORD_UUID, pwd_bytes, response=True)
    await client.write_gatt_char(REV1_COMMISSION_UUID, b"\x00", response=True)
