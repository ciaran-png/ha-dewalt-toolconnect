"""The DEWALT Tool Connect integration."""

from __future__ import annotations

from datetime import timedelta
from functools import partial
import logging

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_time_interval

from .const import CACHE_REFRESH_SECONDS, CONF_ADDRESS
from .coordinator import (
    DewaltConfigEntry,
    DewaltToolConnectCoordinator,
    process_service_info,
)

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.SENSOR]

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: DewaltConfigEntry) -> None:
    """Set up a DEWALT Tool Connect tag from a config entry."""
    address: str = entry.data[CONF_ADDRESS]
    coordinator = DewaltToolConnectCoordinator(
        hass,
        _LOGGER,
        address=address,
        update_method=partial(process_service_info, hass, entry),
    )
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Start only after every platform has subscribed.
    entry.async_on_unload(coordinator.async_start())
    entry.async_on_unload(
        async_track_time_interval(
            hass,
            coordinator.async_refresh_from_cache,
            timedelta(seconds=CACHE_REFRESH_SECONDS),
        )
    )


async def async_unload_entry(hass: HomeAssistant, entry: DewaltConfigEntry) -> None:
    """Unload a config entry."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)
