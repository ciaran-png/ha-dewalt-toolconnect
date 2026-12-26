"""Sensors for DEWALT Tool Connect tags."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.bluetooth.passive_update_processor import (
    PassiveBluetoothDataProcessor,
    PassiveBluetoothDataUpdate,
    PassiveBluetoothEntityKey,
    PassiveBluetoothProcessorEntity,
)
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import (
    CELL_HEALTH_OPTIONS,
    KEY_CELL_HEALTH,
    KEY_LAST_SEEN,
    KEY_NEAREST_SCANNER,
    KEY_RAW_VOLTAGE,
    KEY_SIGNAL_STRENGTH,
    KEY_TEMPERATURE,
)
from .coordinator import DewaltConfigEntry
from .entity import device_info_for_update
from .models import TagUpdate, build_sensor_values

SENSOR_DESCRIPTIONS: dict[str, SensorEntityDescription] = {
    # Ambient temperature, raw byte minus 40, in degrees Fahrenheit (docs/02).
    KEY_TEMPERATURE: SensorEntityDescription(
        key=KEY_TEMPERATURE,
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.FAHRENHEIT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    # The raw voltage byte. No volts scale is verified, so no unit is claimed.
    KEY_RAW_VOLTAGE: SensorEntityDescription(
        key=KEY_RAW_VOLTAGE,
        translation_key=KEY_RAW_VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    KEY_CELL_HEALTH: SensorEntityDescription(
        key=KEY_CELL_HEALTH,
        translation_key=KEY_CELL_HEALTH,
        device_class=SensorDeviceClass.ENUM,
        options=CELL_HEALTH_OPTIONS,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    KEY_SIGNAL_STRENGTH: SensorEntityDescription(
        key=KEY_SIGNAL_STRENGTH,
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    # When an adapter or proxy last heard the tag.
    KEY_LAST_SEEN: SensorEntityDescription(
        key=KEY_LAST_SEEN,
        translation_key=KEY_LAST_SEEN,
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    # Name of the adapter or proxy that delivered the best recent advertisement.
    KEY_NEAREST_SCANNER: SensorEntityDescription(
        key=KEY_NEAREST_SCANNER,
        translation_key=KEY_NEAREST_SCANNER,
    ),
}


def sensor_update_to_bluetooth_data_update(
    update: TagUpdate,
) -> PassiveBluetoothDataUpdate[int | str | datetime | None]:
    """Convert a TagUpdate into a passive processor update."""
    values = build_sensor_values(update)
    return PassiveBluetoothDataUpdate(
        devices=device_info_for_update(update),
        entity_descriptions={
            PassiveBluetoothEntityKey(key, None): SENSOR_DESCRIPTIONS[key]
            for key in values
        },
        entity_data={
            PassiveBluetoothEntityKey(key, None): value for key, value in values.items()
        },
        # None overrides names restored from storage, so translations apply.
        entity_names={PassiveBluetoothEntityKey(key, None): None for key in values},
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DewaltConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the DEWALT Tool Connect sensors."""
    coordinator = entry.runtime_data
    processor = PassiveBluetoothDataProcessor(sensor_update_to_bluetooth_data_update)
    entry.async_on_unload(
        processor.async_add_entities_listener(
            DewaltToolConnectSensorEntity, async_add_entities
        )
    )
    entry.async_on_unload(
        coordinator.async_register_processor(processor, SensorEntityDescription)
    )


class DewaltToolConnectSensorEntity(
    PassiveBluetoothProcessorEntity[
        PassiveBluetoothDataProcessor[int | str | None, TagUpdate]
    ],
    SensorEntity,
):
    """A DEWALT Tool Connect sensor."""

    def __init__(
        self,
        processor: PassiveBluetoothDataProcessor[int | str | None, TagUpdate],
        entity_key: PassiveBluetoothEntityKey,
        description: SensorEntityDescription,
        context: Any = None,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(processor, entity_key, description, context)
        # A description restored after a restart has its enums flattened to
        # text, and Home Assistant then no longer converts the temperature.
        self.entity_description = SENSOR_DESCRIPTIONS.get(entity_key.key, description)

    @property
    def native_value(self) -> int | str | datetime | None:
        """Return the native value."""
        value = self.processor.entity_data.get(self.entity_key)
        if isinstance(value, str) and self.entity_description.key == KEY_LAST_SEEN:
            # A timestamp restored from storage after a restart comes back as text.
            return dt_util.parse_datetime(value)
        return value

    async def async_added_to_hass(self) -> None:
        """Also rewrite the receiver sensor when only its room changes."""
        await super().async_added_to_hass()
        if self.entity_description.key != KEY_NEAREST_SCANNER:
            return
        coordinator = getattr(self.processor, "coordinator", None)
        if coordinator is not None and hasattr(coordinator, "async_add_room_listener"):
            self.async_on_remove(coordinator.async_add_room_listener(self.async_write_ha_state))

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """The receiver sensor carries the room that receiver sits in.

        Absent when the receiver has no area, and after a restart until the
        first advert, so a restored sensor simply has no room yet.
        """
        if self.entity_description.key != KEY_NEAREST_SCANNER:
            return None
        room = getattr(getattr(self.processor, "coordinator", None), "last_room", None)
        return {"room": room} if room else None
