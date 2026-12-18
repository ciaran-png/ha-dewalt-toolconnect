"""The DEWALT Tool Connect integration."""

from __future__ import annotations

from datetime import timedelta
from functools import partial
import logging

from homeassistant.const import Platform
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_time_interval

from .const import CACHE_REFRESH_SECONDS, CONF_ADDRESS, DOMAIN
from .coordinator import (
    DewaltConfigEntry,
    DewaltToolConnectCoordinator,
    process_service_info,
)

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.SENSOR]

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


# No async_setup on purpose. Home Assistant also runs it when a discovered tag
# is ignored, and never calls async_remove_entry for an ignored tag, so the
# card is registered from async_setup_entry only.


async def _async_register_card(hass: HomeAssistant) -> None:
    """Serve the card. A failure here never stops the tags from working."""
    try:
        from .frontend import async_register_card  # noqa: PLC0415

        await async_register_card(hass)
    except Exception:  # noqa: BLE001
        _LOGGER.warning("Could not load the DEWALT tag card", exc_info=True)


async def async_setup_entry(hass: HomeAssistant, entry: DewaltConfigEntry) -> None:
    """Set up a DEWALT Tool Connect tag from a config entry."""
    # Serves the card and adds its resource once a tag exists. Safe to repeat
    # per tag; also puts the resource back if the last tag was removed and a
    # new one added in this run.
    await _async_register_card(hass)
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

    @callback
    def _registry_changed(_event: Event) -> None:
        # A proxy moved to another room, or a room renamed: show it now.
        coordinator.async_refresh_from_cache()

    for event_type in (dr.EVENT_DEVICE_REGISTRY_UPDATED, ar.EVENT_AREA_REGISTRY_UPDATED):
        entry.async_on_unload(hass.bus.async_listen(event_type, _registry_changed))


async def async_unload_entry(hass: HomeAssistant, entry: DewaltConfigEntry) -> None:
    """Unload a config entry."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: DewaltConfigEntry) -> None:
    """The last tag removed takes its dashboard resource with it."""
    from .frontend import async_unregister_card  # noqa: PLC0415

    await async_unregister_card(hass, entry.entry_id)
