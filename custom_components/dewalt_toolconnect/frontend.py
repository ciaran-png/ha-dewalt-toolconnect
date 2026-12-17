"""Serve the DEWALT tag card from the integration folder.

The card is one plain JavaScript file. It is registered once per Home
Assistant start and loaded on every frontend page, so it works in storage
and YAML dashboards with no resources entry. The URL carries the version and
a short file hash so browsers drop old copies after an update.
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path

from homeassistant.components import frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

CARD_FILE = "dewalt-tag-card.js"
CARD_URL = f"/{DOMAIN}/frontend/{CARD_FILE}"
_REGISTERED = f"{DOMAIN}_card_registered"


def _card_version(folder: Path) -> str:
    """Return 'version-hash8' for the cache-busting query string."""
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    digest = hashlib.sha256((folder / "frontend" / CARD_FILE).read_bytes()).hexdigest()
    return f"{manifest.get('version', '0')}-{digest[:8]}"


async def async_register_card(hass: HomeAssistant) -> None:
    """Serve the card file and ask the frontend to load it. Runs once."""
    if hass.data.get(_REGISTERED):
        return
    hass.data[_REGISTERED] = True
    folder = Path(__file__).parent
    path = folder / "frontend" / CARD_FILE
    try:
        await hass.http.async_register_static_paths(
            [StaticPathConfig(CARD_URL, str(path), True)]
        )
    except RuntimeError:
        # Already served, for example after the integration was reloaded.
        _LOGGER.debug("Card path %s is already registered", CARD_URL)
    version = await hass.async_add_executor_job(_card_version, folder)
    frontend.add_extra_js_url(hass, f"{CARD_URL}?v={version}")
