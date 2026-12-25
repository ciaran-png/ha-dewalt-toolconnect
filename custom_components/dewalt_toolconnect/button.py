"""Identify button for DEWALT Tool Connect tags.

Pressing it opens one short GATT session: connect, run the verified Identify
sequence, disconnect. Nothing stays connected, so the sealed CR2450 cell is
not drained between presses.
"""

from __future__ import annotations

import asyncio
import logging
import time

from bleak.exc import BleakCharacteristicNotFoundError, BleakError
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection

from homeassistant.components import bluetooth
from homeassistant.components.button import (
    ButtonDeviceClass,
    ButtonEntity,
    ButtonEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    CONF_ADDRESS,
    CONF_PASSWORD,
    CONF_PTI,
    CONNECT_MAX_ATTEMPTS,
    DOMAIN,
    GATT_SESSION_TIMEOUT_SECONDS,
    IDENTIFY_SECONDS,
    KEY_IDENTIFY,
    MANUFACTURER,
    VERIFIED_GATT_PTI_CODES,
)
from .coordinator import DewaltConfigEntry, scanner_display_name
from .gatt import (
    PasswordRefusedError,
    clear_service_cache,
    connected_receiver,
    error_text,
    identify_tag_rev1,
)
from .models import decode_manufacturer_data, normalize_password

_LOGGER = logging.getLogger(__name__)

IDENTIFY_DESCRIPTION = ButtonEntityDescription(
    key=KEY_IDENTIFY,
    device_class=ButtonDeviceClass.IDENTIFY,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DewaltConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Identify button for tags with a verified GATT path.

    The button is added only while an owner password is stored. The options
    flow reloads the entry when a password is added or cleared.
    """
    if entry.data.get(CONF_PTI) not in VERIFIED_GATT_PTI_CODES:
        return
    if not entry.data.get(CONF_PASSWORD):
        return
    async_add_entities([DewaltIdentifyButton(entry)])


class DewaltIdentifyButton(ButtonEntity):
    """Ask the tag to blink its blue LED for 10 seconds."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    entity_description = IDENTIFY_DESCRIPTION

    def __init__(self, entry: DewaltConfigEntry) -> None:
        """Initialize the button."""
        self._entry = entry
        address: str = entry.data[CONF_ADDRESS]
        self._address = address
        self._attr_unique_id = f"{address}-{KEY_IDENTIFY}"
        # Same bluetooth connection as the passive entities, so Home Assistant
        # attaches the button to the same device.
        self._attr_device_info = DeviceInfo(
            connections={(CONNECTION_BLUETOOTH, address)},
            manufacturer=MANUFACTURER,
            name=entry.title,
        )

    async def async_press(self) -> None:
        """Connect, send Identify, and always disconnect."""
        await async_identify_tag(self.hass, self._entry)


async def async_identify_tag(hass: HomeAssistant, entry: DewaltConfigEntry) -> None:
    """Run one Identify session against the tag behind this entry.

    The password is read at press time so a change in the options flow
    applies without a reload. It is never logged.
    """
    stored = entry.data.get(CONF_PASSWORD)
    if not stored:
        raise HomeAssistantError(
            "No password is saved for this tag. Add it under the tag's settings, Configure.",
            translation_domain=DOMAIN,
            translation_key="no_password",
        )
    try:
        password = normalize_password(stored)
    except ValueError as err:
        raise HomeAssistantError(
            "The saved password is not 8 letters and numbers. Change it under the tag's settings, Configure.",
            translation_domain=DOMAIN,
            translation_key="invalid_password",
        ) from err

    address: str = entry.data[CONF_ADDRESS]
    # Never write c401 or c404 to a factory tag. Refuse when the newest
    # Tool Connect advert says the tag is not commissioned. No cached advert,
    # or only the interleaved iBeacon frame, is not evidence either way.
    last = bluetooth.async_last_service_info(hass, address, connectable=False)
    newest = (
        decode_manufacturer_data(last.manufacturer_data, entry.unique_id)
        if last is not None
        else None
    )
    if newest is not None and not newest.is_commissioned:
        raise HomeAssistantError(
            "The tag says it is not set up, so nothing was sent. Delete this device, then add the tag again and choose Set it up now.",
            translation_domain=DOMAIN,
            translation_key="not_commissioned",
        )

    ble_device = bluetooth.async_ble_device_from_address(hass, address, connectable=True)
    if ble_device is None:
        raise HomeAssistantError(
            "The tag is out of range of every Bluetooth adapter or proxy that can connect. Move it closer and try again.",
            translation_domain=DOMAIN,
            translation_key="out_of_range",
        )

    coordinator = entry.runtime_data
    async with coordinator.gatt_lock:
        _LOGGER.debug(
            "Find it: connecting to %s, last heard by %s",
            entry.title,
            scanner_display_name(hass, last.source) if last is not None else None,
        )
        started = time.monotonic()
        try:
            client = await establish_connection(
                BleakClientWithServiceCache,
                ble_device,
                entry.title,
                max_attempts=CONNECT_MAX_ATTEMPTS,
            )
        except (BleakError, TimeoutError) as err:
            _LOGGER.debug(
                "Find it: could not connect to %s after %.1f s: %s",
                entry.title,
                time.monotonic() - started,
                error_text(err),
            )
            raise HomeAssistantError(
                "Could not connect to the tag. Move it closer to a Bluetooth proxy and try again.",
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
            ) from err
        _LOGGER.debug(
            "Find it: connected to %s through %s in %.1f s",
            entry.title,
            connected_receiver(client),
            time.monotonic() - started,
        )
        try:
            # Hard cap so a stalled write cannot hold the link open.
            async with asyncio.timeout(GATT_SESSION_TIMEOUT_SECONDS):
                await identify_tag_rev1(client, password, seconds=IDENTIFY_SECONDS)
            _LOGGER.debug("Find it: %s acknowledged every write", entry.title)
        except (BleakError, TimeoutError) as err:
            # The error text comes from the Bluetooth stack. Never the password.
            _LOGGER.debug("Find it: session with %s failed: %s", entry.title, error_text(err))
            if isinstance(err, BleakCharacteristicNotFoundError):
                await clear_service_cache(client)
            if not isinstance(err, PasswordRefusedError) or not client.is_connected:
                # A dropped or stalled link, a missing characteristic or a
                # Bluetooth error. That says nothing about the password.
                raise HomeAssistantError(
                    "Home Assistant connected to the tag, but the request to blink did not finish. This alone does not mean the saved password is wrong. Move the tag closer to a Bluetooth proxy and try again.",
                    translation_domain=DOMAIN,
                    translation_key="identify_failed",
                ) from err
            # The link held and the tag refused after the password was sent.
            entry.async_start_reauth(hass)
            raise HomeAssistantError(
                "The tag refused the request after the saved password was sent, so that password may be wrong. Home Assistant has asked for the right one under Settings, Devices and services.",
                translation_domain=DOMAIN,
                translation_key="identify_refused",
            ) from err
        finally:
            try:
                await client.disconnect()
            except (BleakError, TimeoutError):
                _LOGGER.debug("Find it: disconnect from %s failed", entry.title)
