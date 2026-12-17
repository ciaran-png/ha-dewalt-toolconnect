"""Passive Bluetooth coordinator for DEWALT Tool Connect tags."""

from __future__ import annotations

import asyncio
import dataclasses
import logging
from collections.abc import Callable
from datetime import datetime, timedelta

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import (
    BluetoothScanningMode,
    BluetoothServiceInfoBleak,
)
from homeassistant.components.bluetooth.passive_update_processor import (
    PassiveBluetoothProcessorCoordinator,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util

from .const import BUTTON_HELD_MAX_AGE_SECONDS
from .models import TagUpdate, decode_manufacturer_data

type DewaltConfigEntry = ConfigEntry[DewaltToolConnectCoordinator]


def scanner_display_name(hass: HomeAssistant, source: str | None) -> str | None:
    """Return the friendly name of the scanner or proxy that heard the tag."""
    if not source:
        return None
    scanner = bluetooth.async_scanner_by_source(hass, source)
    if scanner is not None and getattr(scanner, "name", None):
        return scanner.name
    return source


def scanner_area_name(hass: HomeAssistant, source: str | None) -> str | None:
    """Return the area of the adapter or proxy that heard the tag, if it has one."""
    if not source:
        return None
    registry = dr.async_get(hass)
    mac = source.lower()
    connections = {(dr.CONNECTION_NETWORK_MAC, mac), (dr.CONNECTION_BLUETOOTH, source.upper())}
    if hasattr(registry, "async_get_devices"):  # Home Assistant 2026.12 and later.
        devices = registry.async_get_devices(connections=connections)
    else:
        devices = [d for d in [registry.async_get_device(connections=connections)] if d]
    device = next((d for d in devices if d.area_id), None)
    if device is None:
        return None
    area = ar.async_get(hass).async_get_area(device.area_id)
    return area.name if area else None


def wall_clock_minute(monotonic_time: float | None) -> datetime | None:
    """Turn an advert's monotonic receive time into a wall-clock minute."""
    if monotonic_time is None:
        return None
    age = max(0.0, bluetooth.MONOTONIC_TIME() - monotonic_time)
    seen = dt_util.utcnow() - timedelta(seconds=age)
    return seen.replace(second=0, microsecond=0)


def process_service_info(
    hass: HomeAssistant,
    entry: ConfigEntry,
    service_info: BluetoothServiceInfoBleak,
) -> TagUpdate:
    """Turn one BluetoothServiceInfoBleak into a TagUpdate.

    Frames without Tool Connect data (the interleaved iBeacon frame) still
    produce an update that carries RSSI and the receiving scanner, with no
    advertisement fields. This function never raises on unknown frames.
    """
    adv = decode_manufacturer_data(service_info.manufacturer_data, entry.unique_id)
    return TagUpdate(
        advertisement=adv,
        rssi=service_info.rssi,
        source=service_info.source,
        scanner_name=scanner_display_name(hass, service_info.source),
        device_name=entry.title,
        last_seen=wall_clock_minute(getattr(service_info, "time", None)),
        suggested_area=scanner_area_name(hass, service_info.source),
    )


class DewaltToolConnectCoordinator(PassiveBluetoothProcessorCoordinator[TagUpdate]):
    """Coordinator that listens to every adapter and proxy, passively."""

    def __init__(
        self,
        hass: HomeAssistant,
        logger: logging.Logger,
        address: str,
        update_method: Callable[[BluetoothServiceInfoBleak], TagUpdate],
    ) -> None:
        """Initialize the coordinator.

        connectable=False lets advertisements from every scanner count,
        including proxies that cannot open connections.
        """
        super().__init__(
            hass,
            logger,
            address=address,
            mode=BluetoothScanningMode.PASSIVE,
            update_method=update_method,
            connectable=False,
        )
        # One GATT session at a time per tag.
        self.gatt_lock = asyncio.Lock()

    @callback
    def async_refresh_from_cache(self, _now: datetime | None = None) -> None:
        """Re-read RSSI and the receiving scanner from Home Assistant's cache.

        Home Assistant only calls back when the advertisement payload changes,
        so RSSI and the nearest scanner would otherwise go stale while the tag
        repeats the same frame. This reads memory only. It never scans,
        connects or wakes the tag.
        """
        service_info = bluetooth.async_last_service_info(
            self.hass, self.address, connectable=False
        )
        if service_info is None:
            return
        update = self._update_method(service_info)
        if bluetooth.MONOTONIC_TIME() - service_info.time > BUTTON_HELD_MAX_AGE_SECONDS:
            # A hold longer than 10 s powers the tag off, so its last frame
            # can say "held" forever. An old cached frame is not a live hold.
            update = dataclasses.replace(update, button_stale=True)
        self.async_set_updated_data(update)
