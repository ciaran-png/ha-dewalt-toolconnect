"""Passive BLE advertisement decoder for DEWALT Tool Connect tags, chips, and batteries."""

from __future__ import annotations

from dataclasses import dataclass

SBD_COMPANY_ID = 0x00FE
TOOL_CONNECT_SERVICE_UUID = "0000face-0000-1000-8000-00805f9b34fb"

# Hardware Rev 1 (PTI FE0201) GATT Services & Characteristics (verified on DCE041 FW 01.05.0120)
REV1_PAIR_SERVICE_UUID = "c374034f-4c74-bebe-8d47-76c39307c400"
REV1_PAIRING_CONTROL_UUID = "c374034f-4c74-bebe-8d47-76c39307c401"
REV1_COMMISSION_UUID = "c374034f-4c74-bebe-8d47-76c39307c402"
REV1_FIRST_PAIRING_DATE_UUID = "c374034f-4c74-bebe-8d47-76c39307c403"
REV1_AUTH_PASSWORD_UUID = "c374034f-4c74-bebe-8d47-76c39307c404"
REV1_AUTH_RESULT_UUID = "c374034f-4c74-bebe-8d47-76c39307c405"
REV1_BEACON_UUID = "c374034f-4c74-bebe-8d47-76c39307c408"
REV1_BEACON_CONTROL_UUID = "c374034f-4c74-bebe-8d47-76c39307c40b"
REV1_TAG_SERVICE_UUID = "18ea0000-5b42-11e6-bdf4-0800200c9a66"
REV1_TAG_IDENTIFY_CHAR_UUID = "18ea0001-5b42-11e6-bdf4-0800200c9a66"

# Hardware Rev 2+ / Tools GATT Services & Characteristics
TOOL_SERVICE_UUID = "18ea8290-5b42-11e6-bdf4-0800200c9a66"
TAG_IDENTIFY_CHAR_UUID = "18ea82ba-5b42-11e6-bdf4-0800200c9a66"
TOOL_IDENTIFY_CHAR_UUID = "18ea8294-5b42-11e6-bdf4-0800200c9a66"

KNOWN_PTI_MODELS: dict[str, str] = {
    "FE0201": "DCE041 Tool Connect Tag (Rev 1)",
    "FE0202": "DCE041 Tool Connect Tag (Rev 2)",
    "FE0203": "DCE041 Tool Connect Tag (Rev 3)",
    "FE0204": "DCE045 Tool Connect Tag",
    "FD0301": "DCE042 Tool Connect Chip",
}


@dataclass(frozen=True)
class ToolConnectAdvertisement:
    """Decoded passive telemetry from a DEWALT Tool Connect BLE frame."""

    pti_code: str
    model_name: str
    embedded_mac: str
    raw_voltage_byte: int | None
    raw_temperature_byte: int | None
    temperature_f_approx: int | None
    cell_health: int | None
    is_button_pressed: bool
    is_beaconing: bool
    is_pairing_mode: bool
    is_commissioned: bool


def _normalize_buffer(company_id: int, payload: bytes) -> bytes:
    """Normalize manufacturer data to include the 2-byte LE company_id prefix (fe 00)."""
    if len(payload) >= 22 and payload[0] == (company_id & 0xFF) and payload[1] == ((company_id >> 8) & 0xFF):
        return payload
    return bytes([company_id & 0xFF, (company_id >> 8) & 0xFF]) + payload


def decode_manufacturer_payload(company_id: int, payload: bytes) -> ToolConnectAdvertisement | None:
    """Decode a Stanley Black & Decker (0x00FE) manufacturer payload.

    Verified over-the-air layout (22-byte buffer including `fe 00` company ID):
      buf[0..1]  : 0xFE 0x00 (Bluetooth SIG Company ID 0x00FE)
      buf[2]     : PTI[0] (e.g. 0xFE for TAG, 0xFD for CHIP)
      buf[3..8]  : 6-byte hardware MAC in little-endian order
      buf[9]     : PTI[2] (hardware revision, e.g. 0x01)
      buf[10]    : PTI[1] (device family, e.g. 0x02)
      buf[11]    : status flags (bit 6 = button held, bit 7 = commissioned)
    """
    if company_id != SBD_COMPANY_ID:
        return None

    buf = _normalize_buffer(company_id, payload)
    if len(buf) < 13:
        return None

    pti = f"{buf[2]:02X}{buf[10]:02X}{buf[9]:02X}"
    mac = ":".join(f"{b:02X}" for b in reversed(buf[3:9]))
    flags = buf[11]
    is_button_pressed = bool((flags >> 6) & 0x01)
    is_commissioned = bool((flags >> 7) & 0x01)
    raw_temp: int | None = None
    temp_f: int | None = None

    if pti == "FE0201":
        if len(buf) < 15:
            return None
        cell_health = (buf[13] >> 1) & 0x03
        raw_v = buf[14] if is_commissioned or buf[14] != 0 else None
        is_beaconing = bool(flags & 0x01) or is_commissioned
        is_pairing = is_button_pressed and not is_commissioned
        if is_commissioned and len(buf) >= 21 and buf[20] != 0:
            raw_temp = buf[20]
            temp_f = raw_temp - 40
    else:
        is_beaconing = bool((flags >> 1) & 0x01)
        # docs/02 verifies cell health for FE0201 only. No source gives its
        # place for other models, so it is not reported for them.
        cell_health = None
        is_pairing = bool((flags >> 5) & 0x01)
        raw_v = buf[12] if is_commissioned or buf[12] != 0 else None

    return ToolConnectAdvertisement(
        pti_code=pti,
        model_name=KNOWN_PTI_MODELS.get(pti, f"DEWALT Tool Connect ({pti})"),
        embedded_mac=mac,
        raw_voltage_byte=raw_v,
        raw_temperature_byte=raw_temp,
        temperature_f_approx=temp_f,
        cell_health=cell_health,
        is_button_pressed=is_button_pressed,
        is_beaconing=is_beaconing,
        is_pairing_mode=is_pairing,
        is_commissioned=is_commissioned,
    )
