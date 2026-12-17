"""Pure helpers that turn a decoded advertisement into entity values.

Nothing here imports Home Assistant, so the logic is testable on any machine.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from .const import (
    CELL_HEALTH_OPTIONS,
    FULL_TELEMETRY_PTI_CODES,
    KEY_BUTTON_HELD,
    KEY_CELL_HEALTH,
    KEY_COMMISSIONED,
    KEY_LAST_SEEN,
    KEY_NEAREST_SCANNER,
    KEY_RAW_VOLTAGE,
    KEY_SIGNAL_STRENGTH,
    KEY_TEMPERATURE,
)
from .parser import SBD_COMPANY_ID, ToolConnectAdvertisement, decode_manufacturer_payload

PASSWORD_LENGTH = 8
PASSWORD_ALPHABET = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")


@dataclass(frozen=True)
class TagUpdate:
    """One processed advertisement for one tag."""

    advertisement: ToolConnectAdvertisement | None
    rssi: int | None
    source: str | None
    scanner_name: str | None
    device_name: str | None = None
    # True when this update comes from a cached advert too old to show a live
    # button hold. Button held then reads off.
    button_stale: bool = False
    # Wall-clock time of the newest advert, rounded down to the minute so
    # the sensor changes at most once a minute.
    last_seen: datetime | None = None
    # Area of the adapter or proxy that heard the tag, offered for a new device.
    suggested_area: str | None = None
    # Room (area) of the adapter or proxy that heard this advert, if it has one.
    room: str | None = None


def decode_manufacturer_data(
    manufacturer_data: Mapping[int, bytes] | None,
    expected_mac: str | None = None,
) -> ToolConnectAdvertisement | None:
    """Decode the 0x00FE entry of a manufacturer_data mapping.

    Returns None when the frame is not a Tool Connect frame, for example the
    Apple iBeacon frame the tag interleaves, or when the embedded MAC does not
    match the expected tag.
    """
    if not manufacturer_data:
        return None
    payload = manufacturer_data.get(SBD_COMPANY_ID)
    if not payload:
        return None
    adv = decode_manufacturer_payload(SBD_COMPANY_ID, bytes(payload))
    if adv is None:
        return None
    if expected_mac is not None and adv.embedded_mac != expected_mac.upper():
        return None
    return adv


def cell_health_name(code: int | None) -> str | None:
    """Map the 2-bit cell health code to an enum option."""
    if code is None or not 0 <= code < len(CELL_HEALTH_OPTIONS):
        return None
    return CELL_HEALTH_OPTIONS[code]


def tag_title(adv: ToolConnectAdvertisement) -> str:
    """Return a short name such as 'DEWALT tag EEFF'.

    The model (for example DCE041 Tool Connect Tag (Rev 1)) stays on the
    device page, so the name only needs to tell two tags apart.
    """
    suffix = adv.embedded_mac.replace(":", "")[-4:]
    kind = "chip" if "chip" in adv.model_name.lower() else "tag"
    return f"DEWALT {kind} {suffix}"


def build_sensor_values(update: TagUpdate) -> dict[str, int | str | datetime | None]:
    """Return sensor key to value for this update.

    For a Tool Connect frame every sensor the model carries gets a key, with
    None when the frame has no value. Home Assistant's passive processor keeps
    the old value of any key that is left out, so a missing key would freeze
    the last commissioned reading after an unpair. Frames without Tool Connect
    data (the interleaved iBeacon frame) carry only the radio fields.
    """
    values: dict[str, int | str | datetime | None] = {}
    if update.rssi is not None:
        values[KEY_SIGNAL_STRENGTH] = update.rssi
    if update.scanner_name:
        values[KEY_NEAREST_SCANNER] = update.scanner_name
    if update.last_seen is not None:
        values[KEY_LAST_SEEN] = update.last_seen
    adv = update.advertisement
    if adv is None:
        return values
    values[KEY_RAW_VOLTAGE] = adv.raw_voltage_byte
    if adv.pti_code in FULL_TELEMETRY_PTI_CODES:
        values[KEY_TEMPERATURE] = adv.temperature_f_approx
        # An uncommissioned frame has an all-zero health byte, which would
        # decode as excellent. Report health only while commissioned.
        values[KEY_CELL_HEALTH] = (
            cell_health_name(adv.cell_health) if adv.is_commissioned else None
        )
    return values


def build_binary_values(update: TagUpdate) -> dict[str, bool]:
    """Return binary sensor key to state for this update."""
    adv = update.advertisement
    if adv is None:
        return {}
    return {
        KEY_BUTTON_HELD: adv.is_button_pressed and not update.button_stale,
        KEY_COMMISSIONED: adv.is_commissioned,
    }


def normalize_password(raw: str) -> str:
    """Strip spaces, upper-case and validate an owner password.

    Raises ValueError when the result is not exactly [A-Z0-9]{8}. The error
    text never contains the password.
    """
    password = (raw or "").strip().upper()
    if len(password) != PASSWORD_LENGTH or any(c not in PASSWORD_ALPHABET for c in password):
        raise ValueError("Owner password must be exactly 8 characters, A-Z and 0-9 only.")
    return password
