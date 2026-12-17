"""Constants for the DEWALT Tool Connect integration.

This module imports nothing from Home Assistant so tests and tools can use it.
"""

from __future__ import annotations

DOMAIN = "dewalt_toolconnect"
MANUFACTURER = "DEWALT"

# Config entry data keys. CONF_ADDRESS and CONF_PASSWORD use the same strings
# as homeassistant.const.
CONF_ADDRESS = "address"
CONF_PASSWORD = "password"
CONF_PTI = "pti"
CONF_BEACON_UUID = "beacon_uuid"
CONF_CLEAR_PASSWORD = "clear_password"

# Only hardware Rev 1 (PTI FE0201) has a GATT sequence verified on a real tag
# (docs/02). Commissioning and Identify are offered for these codes only.
VERIFIED_GATT_PTI_CODES = frozenset({"FE0201"})
# Temperature and cell health offsets are verified for these codes only
# (docs/02). Other models report the raw voltage byte alone.
FULL_TELEMETRY_PTI_CODES = frozenset({"FE0201"})

IDENTIFY_SECONDS = 10
# How long the commissioning step waits for the tag to advertise "button held".
COMMISSION_BUTTON_WAIT_SECONDS = 30
CONNECT_MAX_ATTEMPTS = 3
# Hard cap on one GATT session after it connects. A stalled write must not
# keep the link open and drain the coin cell.
GATT_SESSION_TIMEOUT_SECONDS = 15
# After a failed commissioning attempt, how long to watch the adverts for the
# commissioned bit (about two commissioned advertising intervals).
COMMISSION_CONFIRM_SECONDS = 15

# Sensor keys. They double as translation keys where a translation is needed.
KEY_TEMPERATURE = "temperature"
KEY_RAW_VOLTAGE = "coin_cell_raw_voltage"
KEY_CELL_HEALTH = "cell_health"
KEY_SIGNAL_STRENGTH = "signal_strength"
KEY_NEAREST_SCANNER = "nearest_scanner"
KEY_LAST_SEEN = "last_seen"

# Binary sensor keys.
KEY_BUTTON_HELD = "button_held"
KEY_COMMISSIONED = "commissioned"

# Button keys.
KEY_IDENTIFY = "identify"

# Cell health codes in parser order. Only code 0 (excellent) has been seen on
# real hardware. Codes 1 to 3 follow the order given in the build brief.
CELL_HEALTH_OPTIONS = ["excellent", "good", "low", "critical"]

# How often RSSI and the receiving scanner are re-read from Home Assistant's
# own advertisement cache. This reads memory only and never touches the radio.
CACHE_REFRESH_SECONDS = 30
# A cached advert older than this cannot still show a live button hold. The
# tag advertises about every 6 s when commissioned and every 9.6 s when not.
BUTTON_HELD_MAX_AGE_SECONDS = 12
