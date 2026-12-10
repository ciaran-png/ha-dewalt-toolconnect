"""Binary sensors for DEWALT Tool Connect tags."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.components.bluetooth.passive_update_processor import (
    PassiveBluetoothDataProcessor,
    PassiveBluetoothDataUpdate,
    PassiveBluetoothEntityKey,
    PassiveBluetoothProcessorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import KEY_BUTTON_HELD, KEY_COMMISSIONED
from .coordinator import DewaltConfigEntry
from .entity import device_info_for_update
from .models import TagUpdate, build_binary_values

BINARY_SENSOR_DESCRIPTIONS: dict[str, BinarySensorEntityDescription] = {
    # On while the physical button is held (status bit 6).
    KEY_BUTTON_HELD: BinarySensorEntityDescription(
        key=KEY_BUTTON_HELD,
        translation_key=KEY_BUTTON_HELD,
    ),
    # On when the tag is commissioned (status bit 7).
    KEY_COMMISSIONED: BinarySensorEntityDescription(
        key=KEY_COMMISSIONED,
        translation_key=KEY_COMMISSIONED,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
}


def binary_update_to_bluetooth_data_update(
    update: TagUpdate,
) -> PassiveBluetoothDataUpdate[bool | None]:
    """Convert a TagUpdate into a passive processor update."""
    values = build_binary_values(update)
    return PassiveBluetoothDataUpdate(
        devices=device_info_for_update(update),
        entity_descriptions={
            PassiveBluetoothEntityKey(key, None): BINARY_SENSOR_DESCRIPTIONS[key]
            for key in values
        },
        entity_data={
            PassiveBluetoothEntityKey(key, None): value for key, value in values.items()
        },
        entity_names={PassiveBluetoothEntityKey(key, None): None for key in values},
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DewaltConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the DEWALT Tool Connect binary sensors."""
    coordinator = entry.runtime_data
    processor = PassiveBluetoothDataProcessor(binary_update_to_bluetooth_data_update)
    entry.async_on_unload(
        processor.async_add_entities_listener(
            DewaltToolConnectBinarySensorEntity, async_add_entities
        )
    )
    entry.async_on_unload(
        coordinator.async_register_processor(processor, BinarySensorEntityDescription)
    )


class DewaltToolConnectBinarySensorEntity(
    PassiveBluetoothProcessorEntity[
        PassiveBluetoothDataProcessor[bool | None, TagUpdate]
    ],
    BinarySensorEntity,
):
    """A DEWALT Tool Connect binary sensor."""

    @property
    def is_on(self) -> bool | None:
        """Return the state."""
        return self.processor.entity_data.get(self.entity_key)
