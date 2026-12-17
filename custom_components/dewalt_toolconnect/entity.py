"""Shared helpers for the passive entity platforms."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo

from .const import MANUFACTURER
from .models import TagUpdate


def device_info_for_update(update: TagUpdate) -> dict[None, DeviceInfo]:
    """Return the processor device map for one update.

    The passive processor adds the bluetooth identifier and connection itself.
    Frames without Tool Connect data leave the device info untouched.
    """
    adv = update.advertisement
    if adv is None:
        return {}
    fields: dict[str, Any] = {
        "manufacturer": MANUFACTURER,
        "model": adv.model_name,
        "model_id": adv.pti_code,
    }
    if update.device_name:
        fields["name"] = update.device_name
    if update.suggested_area:
        # Used only when the device is first created.
        fields["suggested_area"] = update.suggested_area
    return {None: DeviceInfo(**fields)}
