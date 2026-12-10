"""Passive Bluetooth coordinator for DEWALT Tool Connect tags."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import dataclasses
from datetime import datetime
import logging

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
