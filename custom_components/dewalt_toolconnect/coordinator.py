"""Passive Bluetooth coordinator for DEWALT Tool Connect tags."""

from __future__ import annotations

import asyncio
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


def _entry_ids(device: dr.DeviceEntry) -> list[str]:
    """Return the config entry ids of a device, on newer and older Home Assistant."""
    if hasattr(type(device), "config_entry_id") or "config_entry_id" in vars(device):
        return [device.config_entry_id] if device.config_entry_id else []
    return list(getattr(device, "config_entries", ()) or ())


def _receiver_devices(registry: dr.DeviceRegistry, source: str) -> list[dr.DeviceEntry]:
    """Return the registry devices that carry the receiver's address."""
    found: list[dr.DeviceEntry] = []
    for connection in (
        (dr.CONNECTION_BLUETOOTH, source.upper()),
        (dr.CONNECTION_NETWORK_MAC, source.lower()),
    ):
        if hasattr(registry, "async_get_devices"):  # Home Assistant 2026.12 and later.
            matches = registry.async_get_devices(connections={connection})
        else:
            matches = [d for d in [registry.async_get_device(connections={connection})] if d]
        found.extend(d for d in matches if d not in found)
    return found


def scanner_room_name(hass: HomeAssistant, source: str | None) -> str | None:
    """Return the room (area) of the adapter or proxy that heard the tag.

    A proxy shows up as an ESPHome device and a bluetooth device, and the
    room can sit on either. Look at the devices with the receiver's address
    first, then the device they hang off (via_device_id), then the other
    devices of the same config entry. Every step is an indexed lookup, so
    this is cheap enough to run on each advert, and a proxy moved to another
    room shows at once.
    """
    if not source:
        return None
    registry = dr.async_get(hass)
    devices = _receiver_devices(registry, source)
    area_id = next((d.area_id for d in devices if d.area_id), None)
    if area_id is None:
        for device in devices:
            via = getattr(device, "via_device_id", None)
            parent = registry.async_get(via) if via else None
            if parent is not None and parent.area_id:
                area_id = parent.area_id
                break
    if area_id is None:
        for device in devices:
            for entry_id in _entry_ids(device):
                siblings = dr.async_entries_for_config_entry(registry, entry_id)
                area_id = next((d.area_id for d in siblings if d.area_id), None)
                if area_id:
                    break
            if area_id:
                break
    if area_id is None:
        return None
    area = ar.async_get(hass).async_get_area(area_id)
    return area.name if area else None


def wall_clock_minute(monotonic_time: float | None) -> datetime | None:
    """Turn an advert's monotonic receive time into a wall-clock minute."""
    if monotonic_time is None:
        return None
    age = max(0.0, bluetooth.MONOTONIC_TIME() - monotonic_time)
    seen = dt_util.utcnow() - timedelta(seconds=age)
    return seen.replace(second=0, microsecond=0)


def button_hold_is_old(service_info: BluetoothServiceInfoBleak) -> bool:
    """Return True if an advert is too old to show a live button hold.

    A hold longer than 10 s powers the tag off, so its last frame can say
    "held" forever, and Home Assistant replays that frame to every new
    listener.
    """
    heard = getattr(service_info, "time", None)
    return heard is not None and bluetooth.MONOTONIC_TIME() - heard > BUTTON_HELD_MAX_AGE_SECONDS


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
        button_stale=button_hold_is_old(service_info),
        last_seen=wall_clock_minute(getattr(service_info, "time", None)),
        suggested_area=scanner_area_name(hass, service_info.source),
        room=scanner_room_name(hass, service_info.source),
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
            update_method=self._track_room(update_method),
            connectable=False,
        )
        # One GATT session at a time per tag.
        self.gatt_lock = asyncio.Lock()
        # Room of the receiver that heard the tag last. Memory only: after a
        # restart it comes back with the first advert or cached advert.
        self.last_room: str | None = None
        self._room_changed = False
        self._room_listeners: list[Callable[[], None]] = []

    def _track_room(
        self, update_method: Callable[[BluetoothServiceInfoBleak], TagUpdate]
    ) -> Callable[[BluetoothServiceInfoBleak], TagUpdate]:
        """Wrap the update method so the coordinator remembers the room."""

        def _update(service_info: BluetoothServiceInfoBleak) -> TagUpdate:
            update = update_method(service_info)
            if update.source and update.room != self.last_room:
                self.last_room = update.room
                self._room_changed = True
            return update

        return _update

    @callback
    def async_add_room_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Call listener when the room changes; returns the remove function."""
        self._room_listeners.append(listener)
        return lambda: self._room_listeners.remove(listener)

    @callback
    def _async_notify_room(self) -> None:
        """Tell listeners about a new room, once, after the processors ran."""
        if not self._room_changed:
            return
        self._room_changed = False
        for listener in list(self._room_listeners):
            listener()

    @callback
    def _async_handle_bluetooth_event(
        self,
        service_info: BluetoothServiceInfoBleak,
        change: bluetooth.BluetoothChange,
    ) -> None:
        """Handle an advert, then report a room change."""
        super()._async_handle_bluetooth_event(service_info, change)
        self._async_notify_room()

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
        self.async_set_updated_data(self._update_method(service_info))
        self._async_notify_room()
