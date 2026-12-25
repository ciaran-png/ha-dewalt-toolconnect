"""Local zero-cloud GATT operations for DEWALT Tool Connect tags (DCE041)."""

from __future__ import annotations

import asyncio
import logging
import re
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
CLEAR_CACHE_TIMEOUT_SECONDS = 3
# The value c405 read after an Identify with the correct password (docs/02).
AUTH_RESULT_CORRECT = b"\x01"
# ATT code "insufficient authorization", the only refusal seen from a tag: it
# answers a c402 read that way when no password was sent (docs/02). Code 5
# (insufficient authentication) is about pairing the link, and a proxy reports
# its own stack errors from 0x80 up (133 is one), so neither counts.
REFUSED_ATT_CODE = 0x08


class PasswordRefusedError(BleakError):
    """The tag refused a write that came after the owner password was sent."""


def att_error_code(err: BaseException) -> int | None:
    """Return the GATT error code of a Bluetooth error, or None if it has none.

    A local adapter raises an error with a code. An ESPHome proxy puts it in
    the text: "Bluetooth GATT Error address=... handle=13 error=8 ...".
    """
    code = getattr(err, "code", None)
    if isinstance(code, int):
        return int(code)
    match = re.search(r"Bluetooth GATT Error .*?\berror=(\d+)\b", str(err))
    return int(match.group(1)) if match else None


def error_text(err: BaseException) -> str:
    """Return the error's type and text for a debug line."""
    text = str(err)
    return f"{type(err).__name__}: {text}" if text else type(err).__name__


def connected_receiver(client: BleakClient) -> str:
    """Return the name of the adapter or proxy that holds the link, for a debug line.

    Home Assistant's client picks the receiver and keeps it only in a private
    attribute, so a missing one reads "unknown".
    """
    return getattr(getattr(client, "_connected_scanner", None), "name", None) or "unknown"


async def clear_service_cache(client: BleakClient) -> None:
    """Drop the cached service list, so the next connection reads a new one.

    For a characteristic that is missing from the list. Never raises.
    """
    try:
        async with asyncio.timeout(CLEAR_CACHE_TIMEOUT_SECONDS):
            await client.clear_cache()
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Could not clear the cached service list: %s", error_text(err))
        return
    _LOGGER.debug("Asked for the cached service list to be cleared")


async def _write(client: BleakClient, step: str, char_uuid: str, data: bytes) -> None:
    """Write one value and log the step, never the value: it can be the password."""
    _LOGGER.debug("Writing %s", step)
    await client.write_gatt_char(char_uuid, data, response=True)
    _LOGGER.debug("The tag acknowledged %s", step)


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

    await _write(client, "the password (c404)", REV1_AUTH_PASSWORD_UUID, pwd_bytes)
    try:
        existing_date = bytes(await client.read_gatt_char(REV1_FIRST_PAIRING_DATE_UUID))
    except Exception as err:
        _LOGGER.debug("The first pairing date (c403) could not be read: %s", error_text(err))
        existing_date = b""
    if not any(existing_date):
        await _write(
            client,
            "the first pairing date (c403)",
            REV1_FIRST_PAIRING_DATE_UUID,
            struct.pack("<I", ts),
        )

    await _write(client, "the beacon UUID (c408)", REV1_BEACON_UUID, assigned_beacon.bytes)
    await _write(client, "beacon control (c40b)", REV1_BEACON_CONTROL_UUID, BEACON_CONTROL_ENABLE)
    await _write(client, "the set-up state (c402)", REV1_COMMISSION_UUID, b"\x01")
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
    """Read c405 after a password write and log it.

    c405 read 01 after the correct password (docs/02). What it reads after a
    wrong one is not known, so any other value is a warning in the log and
    nothing more: it does not fail Identify or ask for a new password. It
    runs after the verified writes and has its own short time limit, so a
    failed or stalled read never stops Identify. The password is never
    logged. An outer timeout arrives here as a cancellation, which is not
    caught.
    """
    try:
        async with asyncio.timeout(AUTH_RESULT_READ_TIMEOUT_SECONDS):
            result = bytes(await client.read_gatt_char(REV1_AUTH_RESULT_UUID))
    except (BleakError, TimeoutError) as err:
        _LOGGER.debug("authentication_result (c405) could not be read: %s", error_text(err))
        return
    if result == AUTH_RESULT_CORRECT:
        _LOGGER.debug("authentication_result (c405) after password write: 01")
        return
    _LOGGER.warning(
        "The tag acknowledged Find it, but its authentication result (c405) read "
        "%s and not the 01 seen with a correct password. If the tag did not "
        "blink, check the saved password",
        result.hex() or "empty",
    )


async def identify_tag_rev1(client: BleakClient, owner_password: str, seconds: int = 10) -> None:
    """Ask a commissioned DCE041 tag to blink its blue Identify LED.

    Raises PasswordRefusedError only when the tag answers the password write,
    or the Identify write after it, with a refusal. The write before it needs
    no password, and every other error says nothing about the password.
    """
    pwd_bytes = validate_owner_password(owner_password)
    payload = encode_identify_duration(seconds)

    await _write(client, "pairing control (c401)", REV1_PAIRING_CONTROL_UUID, b"\x01")

    char_uuids = {ch.uuid.lower() for svc in client.services for ch in svc.characteristics}
    target = REV1_TAG_IDENTIFY_CHAR_UUID if REV1_TAG_IDENTIFY_CHAR_UUID in char_uuids else TAG_IDENTIFY_CHAR_UUID
    try:
        await _write(client, "the password (c404)", REV1_AUTH_PASSWORD_UUID, pwd_bytes)
        await _write(client, "Identify", target, payload)
    except BleakError as err:
        if att_error_code(err) == REFUSED_ATT_CODE:
            raise PasswordRefusedError(str(err)) from err
        raise
    # Diagnostics only, after the verified sequence has been sent.
    await _log_auth_result(client)


async def unpair_tag_rev1(client: BleakClient, owner_password: str) -> None:
    """Factory-unpair a commissioned DCE041 tag (returns tag to shelf-sleep)."""
    pwd_bytes = validate_owner_password(owner_password)
    await client.write_gatt_char(REV1_AUTH_PASSWORD_UUID, pwd_bytes, response=True)
    await client.write_gatt_char(REV1_COMMISSION_UUID, b"\x00", response=True)
