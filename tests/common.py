"""Synthetic test fixtures. No real MACs or passwords live here."""

from __future__ import annotations

from collections.abc import Iterator
import contextlib
import logging

SBD = 0x00FE
APPLE = 0x004C

# Embedded MAC FE:EE:DD:CC:BB:AA (little-endian aa bb cc dd ee fe in the frame).
TAG_MAC = "FE:EE:DD:CC:BB:AA"
ADV_ADDRESS = "AA:BB:CC:DD:EE:FF"
TEST_PASSWORD = "TESTPW01"

COMMISSIONED = bytes.fromhex("feaabbccddeefe0102800000a900000000017514")
UNCOMMISSIONED = bytes.fromhex("feaabbccddeefe01020000000000000000000000")
BUTTON_HELD_FACTORY = bytes.fromhex("feaabbccddeefe01024000000000000000000000")
BUTTON_HELD_COMMISSIONED = bytes.fromhex("feaabbccddeefe0102c00000a900000000017514")
# A second synthetic tag, MAC 66:55:44:33:22:11.
OTHER_TAG = bytes.fromhex("fe112233445566" "0102" "80" "0000" "a8" "00000000" "01" "74" "14")
# A DCE042 chip (PTI FD0301), which has no verified GATT path.
CHIP = bytes.fromhex("fd112233445566" "0103" "80" + "00" * 10)
IBEACON = bytes.fromhex("0215" + "00" * 21)


class _Collector(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@contextlib.contextmanager
def capture_integration_logs() -> Iterator[list[logging.LogRecord]]:
    """Collect every record the integration logs, down to DEBUG."""
    logger = logging.getLogger("custom_components.dewalt_toolconnect")
    collector = _Collector()
    old_level = logger.level
    logger.setLevel(logging.DEBUG)
    logger.addHandler(collector)
    try:
        yield collector.records
    finally:
        logger.removeHandler(collector)
        logger.setLevel(old_level)


def leaked(records: list[logging.LogRecord], secret: str) -> list[str]:
    """Return the formatted log lines that contain the secret."""
    lines = []
    for r in records:
        text = r.getMessage()
        if r.exc_info:
            text += "\n" + logging.Formatter().formatException(r.exc_info)
        if secret in text:
            lines.append(text)
    return lines
