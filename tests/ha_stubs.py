"""Light stand-ins for the Home Assistant modules this integration imports.

The test machine has no Home Assistant install. install() puts small fake
modules into sys.modules so the integration modules import and their own
logic can be exercised. The fakes copy the 2026.11 call signatures the
integration relies on; they do not reproduce Home Assistant behaviour beyond
that.
"""

from __future__ import annotations

import asyncio
import dataclasses
import datetime
import enum
import sys
import time
import types
from collections.abc import Callable
from typing import Any, Generic, TypeVar

_T = TypeVar("_T")
_D = TypeVar("_D")

_INSTALLED = False


def _module(name: str, **attrs: Any) -> types.ModuleType:
    mod = sys.modules.get(name)
    if mod is None or not getattr(mod, "__ha_stub__", False):
        mod = types.ModuleType(name)
        mod.__ha_stub__ = True
        mod.__path__ = []  # allow submodules
        sys.modules[name] = mod
    for key, value in attrs.items():
        setattr(mod, key, value)
    parent, _, child = name.rpartition(".")
    if parent:
        setattr(sys.modules[parent], child, mod)
    return mod


# --- homeassistant.const -----------------------------------------------------


class Platform(enum.StrEnum):
    BINARY_SENSOR = "binary_sensor"
    BUTTON = "button"
    SENSOR = "sensor"


class EntityCategory(enum.StrEnum):
    CONFIG = "config"
    DIAGNOSTIC = "diagnostic"


class UnitOfTemperature(enum.StrEnum):
    CELSIUS = "°C"
    FAHRENHEIT = "°F"


# --- homeassistant.core / exceptions ----------------------------------------


class HomeAssistant:
    """Marker class. Tests use FakeHass instances."""


def callback(func: Callable) -> Callable:
    return func


class HomeAssistantError(Exception):
    def __init__(
        self,
        *args: Any,
        translation_domain: str | None = None,
        translation_key: str | None = None,
        translation_placeholders: dict[str, str] | None = None,
    ) -> None:
        super().__init__(*args)
        self.translation_domain = translation_domain
        self.translation_key = translation_key
        self.translation_placeholders = translation_placeholders


class AbortFlow(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


# --- homeassistant.config_entries -------------------------------------------


class ConfigEntry(Generic[_T]):
    def __init__(
        self,
        *,
        data: dict[str, Any],
        unique_id: str | None = None,
        title: str = "Tag",
        options: dict[str, Any] | None = None,
        entry_id: str = "entry1",
        domain: str = "dewalt_toolconnect",
        source: str = "user",
    ) -> None:
        self.data = dict(data)
        self.source = source
        self.unique_id = unique_id
        self.title = title
        self.options = dict(options or {})
        self.entry_id = entry_id
        self.domain = domain
        self.runtime_data: Any = None
        self.unload_callbacks: list[Callable] = []

    def async_start_reauth(self, hass: Any) -> None:
        self.reauth_started = True

    def async_on_unload(self, func: Callable) -> None:
        self.unload_callbacks.append(func)


class _FlowBase:
    hass: Any = None

    def async_show_form(
        self,
        *,
        step_id: str,
        data_schema: Any = None,
        errors: dict[str, str] | None = None,
        description_placeholders: dict[str, str] | None = None,
        last_step: bool | None = None,
    ) -> dict[str, Any]:
        return {
            "type": "form",
            "last_step": last_step,
            "step_id": step_id,
            "data_schema": data_schema,
            "errors": errors or {},
            "description_placeholders": description_placeholders,
        }

    def async_abort(
        self, *, reason: str, description_placeholders: dict[str, str] | None = None
    ) -> dict[str, Any]:
        return {"type": "abort", "reason": reason}

    def async_show_menu(
        self,
        *,
        step_id: str,
        menu_options: list[str],
        description_placeholders: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        return {
            "type": "menu",
            "step_id": step_id,
            "menu_options": list(menu_options),
            "description_placeholders": description_placeholders,
        }

    def async_show_progress(
        self,
        *,
        step_id: str,
        progress_action: str,
        progress_task: Any = None,
        description_placeholders: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        return {
            "type": "progress",
            "step_id": step_id,
            "progress_action": progress_action,
            "progress_task": progress_task,
            "description_placeholders": description_placeholders,
        }

    def async_show_progress_done(self, *, next_step_id: str) -> dict[str, Any]:
        return {"type": "progress_done", "next_step_id": next_step_id}

    def async_update_progress(self, progress: float) -> None:
        self.progress = progress


class ConfigFlow(_FlowBase):
    handler_domain: str | None = None

    def __init_subclass__(cls, domain: str | None = None, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if domain is not None:
            cls.handler_domain = domain

    @property
    def context(self) -> dict[str, Any]:
        if not hasattr(self, "_ctx"):
            self._ctx: dict[str, Any] = {}
        return self._ctx

    @property
    def unique_id(self) -> str | None:
        return self.context.get("unique_id")

    async def async_set_unique_id(
        self, unique_id: str | None = None, *, raise_on_progress: bool = True
    ) -> None:
        self.context["unique_id"] = unique_id

    def _abort_if_unique_id_configured(
        self, updates: dict[str, Any] | None = None, **_: Any
    ) -> None:
        for entry in self.hass.config_entries.async_entries(self.handler_domain):
            if entry.unique_id == self.unique_id:
                if updates:
                    self.hass.config_entries.async_update_entry(
                        entry, data={**entry.data, **updates}
                    )
                raise AbortFlow("already_configured")

    def _async_current_ids(self, include_ignore: bool = True) -> set[str | None]:
        return {
            e.unique_id for e in self.hass.config_entries.async_entries(self.handler_domain)
        }

    def _get_reauth_entry(self) -> ConfigEntry:
        return self.hass.config_entries.async_get_entry(self.context["entry_id"])

    def _get_reconfigure_entry(self) -> ConfigEntry:
        return self.hass.config_entries.async_get_entry(self.context["entry_id"])

    def async_update_reload_and_abort(
        self, entry: ConfigEntry, *, data_updates: dict[str, Any]
    ) -> dict[str, Any]:
        self.hass.config_entries.async_update_entry(entry, data={**entry.data, **data_updates})
        self.hass.config_entries.async_schedule_reload(entry.entry_id)
        source = self.context.get("source", "reconfigure")
        return {"type": "abort", "reason": f"{source}_successful"}

    def async_create_entry(
        self,
        *,
        title: str,
        data: dict[str, Any],
        description: str | None = None,
        description_placeholders: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        return {
            "type": "create_entry",
            "title": title,
            "data": data,
            "description": description,
            "description_placeholders": description_placeholders,
        }


class OptionsFlow(_FlowBase):
    config_entry: Any = None

    def async_create_entry(self, *, data: dict[str, Any]) -> dict[str, Any]:
        return {"type": "create_entry", "data": data}


# --- helpers -----------------------------------------------------------------


@dataclasses.dataclass(kw_only=True)
class DeviceInfo:
    connections: set[tuple[str, str]] | None = None
    identifiers: set[tuple[str, str]] | None = None
    manufacturer: str | None = None
    model: str | None = None
    model_id: str | None = None
    name: str | None = None
    suggested_area: str | None = None


class TextSelectorType(enum.StrEnum):
    TEXT = "text"
    PASSWORD = "password"


@dataclasses.dataclass(kw_only=True)
class TextSelectorConfig:
    type: TextSelectorType = TextSelectorType.TEXT
    autocomplete: str | None = None


class SelectSelectorMode(enum.StrEnum):
    LIST = "list"
    DROPDOWN = "dropdown"


def SelectOptionDict(*, value: str, label: str) -> dict[str, str]:  # noqa: N802
    return {"value": value, "label": label}


@dataclasses.dataclass(kw_only=True)
class SelectSelectorConfig:
    options: list[dict[str, str]]
    mode: SelectSelectorMode | None = None
    translation_key: str | None = None


class SelectSelector:
    def __init__(self, config: SelectSelectorConfig) -> None:
        self.config = config

    def __call__(self, value: Any) -> str:
        if value not in [o["value"] for o in self.config.options]:
            raise ValueError("not an option")
        return value


class TextSelector:
    def __init__(self, config: TextSelectorConfig | None = None) -> None:
        self.config = config

    def __call__(self, value: Any) -> str:
        if not isinstance(value, str):
            raise ValueError("expected str")
        return value


def async_track_time_interval(hass: Any, action: Callable, interval: Any) -> Callable:
    hass.tracked_intervals.append((action, interval))
    return lambda: None


# --- entity descriptions and entities ----------------------------------------


@dataclasses.dataclass(frozen=True, kw_only=True)
class EntityDescription:
    key: str
    translation_key: str | None = None
    device_class: Any = None
    entity_category: Any = None
    entity_registry_enabled_default: bool = True


@dataclasses.dataclass(frozen=True, kw_only=True)
class SensorEntityDescription(EntityDescription):
    native_unit_of_measurement: str | None = None
    state_class: Any = None
    options: list[str] | None = None


@dataclasses.dataclass(frozen=True, kw_only=True)
class BinarySensorEntityDescription(EntityDescription):
    pass


@dataclasses.dataclass(frozen=True, kw_only=True)
class ButtonEntityDescription(EntityDescription):
    pass


class SensorDeviceClass(enum.StrEnum):
    ENUM = "enum"
    SIGNAL_STRENGTH = "signal_strength"
    TEMPERATURE = "temperature"
    TIMESTAMP = "timestamp"


class SensorStateClass(enum.StrEnum):
    MEASUREMENT = "measurement"


class ButtonDeviceClass(enum.StrEnum):
    IDENTIFY = "identify"


class Entity:
    hass: Any = None
    entity_description: Any = None
    _attr_has_entity_name = False
    _attr_unique_id: str | None = None
    _attr_device_info: Any = None


class SensorEntity(Entity):
    pass


class BinarySensorEntity(Entity):
    pass


class ButtonEntity(Entity):
    pass


# --- bluetooth ---------------------------------------------------------------


class BluetoothScanningMode(enum.Enum):
    PASSIVE = "passive"
    ACTIVE = "active"


class BluetoothServiceInfoBleak:
    def __init__(
        self,
        *,
        address: str,
        manufacturer_data: dict[int, bytes],
        rssi: int = -60,
        source: str = "local",
        name: str = "",
        connectable: bool = True,
        time: float | None = None,
    ) -> None:
        self.time = _monotonic() if time is None else time
        self.address = address
        self.manufacturer_data = manufacturer_data
        self.rssi = rssi
        self.source = source
        self.name = name
        self.connectable = connectable


def _monotonic() -> float:
    return time.monotonic()


def BluetoothCallbackMatcher(**kwargs: Any) -> dict[str, Any]:  # noqa: N802
    return dict(kwargs)


def _not_patched(*_: Any, **__: Any) -> Any:
    raise AssertionError("bluetooth API called without a test patch")


@dataclasses.dataclass(frozen=True)
class PassiveBluetoothEntityKey:
    key: str
    device_id: str | None


@dataclasses.dataclass
class PassiveBluetoothDataUpdate(Generic[_T]):
    devices: dict[str | None, Any] = dataclasses.field(default_factory=dict)
    entity_descriptions: dict[PassiveBluetoothEntityKey, Any] = dataclasses.field(
        default_factory=dict
    )
    entity_names: dict[PassiveBluetoothEntityKey, str | None] = dataclasses.field(
        default_factory=dict
    )
    entity_data: dict[PassiveBluetoothEntityKey, _T] = dataclasses.field(
        default_factory=dict
    )


class PassiveBluetoothDataProcessor(Generic[_T, _D]):
    def __init__(self, update_method: Callable, restore_key: str | None = None) -> None:
        self.update_method = update_method
        self.entity_data: dict[PassiveBluetoothEntityKey, Any] = {}
        self.coordinator: Any = None
        self.entity_class: Any = None

    def async_add_entities_listener(self, entity_class: Any, add_entities: Any) -> Callable:
        self.entity_class = entity_class
        return lambda: None

    def async_handle_update(self, update: Any) -> None:
        new = self.update_method(update)
        if not isinstance(new, PassiveBluetoothDataUpdate):
            raise TypeError("update_method must return PassiveBluetoothDataUpdate")
        self.entity_data.update(new.entity_data)


class PassiveBluetoothProcessorCoordinator(Generic[_D]):
    def __init__(
        self,
        hass: Any,
        logger: Any,
        address: str,
        mode: BluetoothScanningMode,
        update_method: Callable,
        connectable: bool = False,
        scan_interval: float | None = None,
        scan_duration: float | None = None,
    ) -> None:
        self.hass = hass
        self.logger = logger
        self.address = address
        self.mode = mode
        self.connectable = connectable
        self._update_method = update_method
        self._processors: list[PassiveBluetoothDataProcessor] = []
        self.started = False

    def async_register_processor(
        self, processor: PassiveBluetoothDataProcessor, entity_description_class: Any = None
    ) -> Callable:
        processor.coordinator = self
        self._processors.append(processor)
        return lambda: self._processors.remove(processor)

    def async_start(self) -> Callable:
        self.started = True
        return lambda: None

    def async_set_updated_data(self, update: Any) -> None:
        for processor in self._processors:
            processor.async_handle_update(update)


class PassiveBluetoothProcessorEntity(Entity, Generic[_T]):
    _attr_has_entity_name = True

    def __init__(
        self,
        processor: Any,
        entity_key: PassiveBluetoothEntityKey,
        description: Any,
        context: Any = None,
    ) -> None:
        self.processor = processor
        self.entity_key = entity_key
        self.entity_description = description


# --- homeassistant.components.frontend / http --------------------------------


def add_extra_js_url(hass: Any, url: str, es5: bool = False) -> None:
    hass.data.setdefault("frontend_extra_module_url", []).append(url)


@dataclasses.dataclass(frozen=True)
class StaticPathConfig:
    url_path: str
    path: str
    cache_headers: bool = True


# --- install -----------------------------------------------------------------


def install() -> None:
    """Install the fake modules. Safe to call more than once."""
    global _INSTALLED
    if _INSTALLED:
        return
    _INSTALLED = True

    _module("homeassistant")
    _module(
        "homeassistant.const",
        Platform=Platform,
        EntityCategory=EntityCategory,
        UnitOfTemperature=UnitOfTemperature,
        SIGNAL_STRENGTH_DECIBELS_MILLIWATT="dBm",
        CONF_ADDRESS="address",
        CONF_PASSWORD="password",
        EVENT_HOMEASSISTANT_STOP="homeassistant_stop",
    )
    _module(
        "homeassistant.core",
        CALLBACK_TYPE=Callable,
        Event=object,
        HomeAssistant=HomeAssistant,
        callback=callback,
    )
    _module("homeassistant.exceptions", HomeAssistantError=HomeAssistantError)
    _module("homeassistant.data_entry_flow", AbortFlow=AbortFlow)
    _module(
        "homeassistant.config_entries",
        ConfigEntry=ConfigEntry,
        ConfigFlow=ConfigFlow,
        ConfigFlowResult=dict,
        OptionsFlow=OptionsFlow,
        SOURCE_IGNORE="ignore",
        SOURCE_IMPORT="import",
    )
    _module("homeassistant.helpers")
    _module(
        "homeassistant.helpers.device_registry",
        CONNECTION_BLUETOOTH="bluetooth",
        CONNECTION_NETWORK_MAC="mac",
        EVENT_DEVICE_REGISTRY_UPDATED="device_registry_updated",
        DeviceInfo=DeviceInfo,
        async_get=lambda hass: hass.device_registry,
    )
    _module(
        "homeassistant.helpers.config_validation",
        config_entry_only_config_schema=lambda domain: None,
    )
    _module("homeassistant.helpers.typing", ConfigType=dict)
    _module(
        "homeassistant.helpers.area_registry",
        EVENT_AREA_REGISTRY_UPDATED="area_registry_updated",
        async_get=lambda hass: hass.area_registry,
    )
    _module("homeassistant.util")
    _module(
        "homeassistant.util.dt",
        utcnow=lambda: datetime.datetime.now(datetime.UTC),
        parse_datetime=datetime.datetime.fromisoformat,
    )
    _module("homeassistant.helpers.entity_platform", AddConfigEntryEntitiesCallback=Callable)
    _module("homeassistant.helpers.event", async_track_time_interval=async_track_time_interval)
    _module(
        "homeassistant.helpers.selector",
        TextSelector=TextSelector,
        TextSelectorConfig=TextSelectorConfig,
        TextSelectorType=TextSelectorType,
        SelectOptionDict=SelectOptionDict,
        SelectSelector=SelectSelector,
        SelectSelectorConfig=SelectSelectorConfig,
        SelectSelectorMode=SelectSelectorMode,
    )
    _module("homeassistant.components")
    _module(
        "homeassistant.components.bluetooth",
        BluetoothScanningMode=BluetoothScanningMode,
        BluetoothServiceInfoBleak=BluetoothServiceInfoBleak,
        BluetoothCallbackMatcher=BluetoothCallbackMatcher,
        MONOTONIC_TIME=_monotonic,
        async_ble_device_from_address=_not_patched,
        async_discovered_service_info=_not_patched,
        async_last_service_info=_not_patched,
        async_process_advertisements=_not_patched,
        async_scanner_by_source=_not_patched,
        async_scanner_count=lambda hass, connectable=True: 1,
    )
    _module(
        "homeassistant.components.bluetooth.passive_update_processor",
        PassiveBluetoothDataProcessor=PassiveBluetoothDataProcessor,
        PassiveBluetoothDataUpdate=PassiveBluetoothDataUpdate,
        PassiveBluetoothEntityKey=PassiveBluetoothEntityKey,
        PassiveBluetoothProcessorCoordinator=PassiveBluetoothProcessorCoordinator,
        PassiveBluetoothProcessorEntity=PassiveBluetoothProcessorEntity,
    )
    _module("homeassistant.components.frontend", add_extra_js_url=add_extra_js_url)
    _module("homeassistant.components.http", StaticPathConfig=StaticPathConfig)
    _module(
        "homeassistant.components.sensor",
        SensorDeviceClass=SensorDeviceClass,
        SensorEntity=SensorEntity,
        SensorEntityDescription=SensorEntityDescription,
        SensorStateClass=SensorStateClass,
    )
    _module(
        "homeassistant.components.binary_sensor",
        BinarySensorEntity=BinarySensorEntity,
        BinarySensorEntityDescription=BinarySensorEntityDescription,
    )
    _module(
        "homeassistant.components.button",
        ButtonDeviceClass=ButtonDeviceClass,
        ButtonEntity=ButtonEntity,
        ButtonEntityDescription=ButtonEntityDescription,
    )

    if "bleak_retry_connector" not in sys.modules:
        try:
            import bleak_retry_connector  # noqa: F401
        except ImportError:

            class BleakClientWithServiceCache:
                pass

            _module(
                "bleak_retry_connector",
                BleakClientWithServiceCache=BleakClientWithServiceCache,
                establish_connection=_not_patched,
            )

    if "probatio" not in sys.modules:
        try:
            import probatio  # noqa: F401
        except ImportError:
            import voluptuous

            sys.modules["probatio"] = voluptuous


class FakeConfigEntries:
    def __init__(self, entries: list[ConfigEntry] | None = None) -> None:
        self.entries = list(entries or [])
        self.forwarded: list[tuple[Any, list]] = []
        self.reloads: list[str] = []

    def async_entries(
        self,
        domain: str | None = None,
        include_ignore: bool = True,
        include_disabled: bool = True,
    ) -> list[ConfigEntry]:
        return [e for e in self.entries if include_ignore or e.source != "ignore"]

    def async_update_entry(self, entry: ConfigEntry, *, data: dict[str, Any]) -> bool:
        entry.data = dict(data)
        return True

    def async_get_entry(self, entry_id: str) -> ConfigEntry | None:
        return next((e for e in self.entries if e.entry_id == entry_id), None)

    def async_entry_for_domain_unique_id(
        self, domain: str, unique_id: str | None
    ) -> ConfigEntry | None:
        return next((e for e in self.entries if e.unique_id == unique_id), None)

    def async_schedule_reload(self, entry_id: str) -> None:
        self.reloads.append(entry_id)

    async def async_forward_entry_setups(self, entry: ConfigEntry, platforms: list) -> None:
        self.forwarded.append((entry, list(platforms)))

    async def async_unload_platforms_or_raise(self, entry: ConfigEntry, platforms: list) -> None:
        self.forwarded = [f for f in self.forwarded if f[0] is not entry]


class FakeHass:
    def __init__(self, entries: list[ConfigEntry] | None = None) -> None:
        self.config_entries = FakeConfigEntries(entries)
        self.tracked_intervals: list[tuple[Callable, Any]] = []
        self.stop_listeners: list[Callable] = []

        def _listen_once(event_type: str, listener: Callable) -> Callable:
            assert event_type == "homeassistant_stop"
            self.stop_listeners.append(listener)
            return lambda: self.stop_listeners.remove(listener)

        self.bus = types.SimpleNamespace(
            async_listen=lambda *_a, **_k: (lambda: None), async_listen_once=_listen_once
        )
        self.device_registry = _FakeRegistry()
        self.area_registry = _FakeRegistry()
        self.data: dict[str, Any] = {}
        self.static_paths: list[Any] = []

        async def _register_static_paths(configs: list[Any]) -> None:
            self.static_paths.extend(configs)

        self.http = types.SimpleNamespace(async_register_static_paths=_register_static_paths)

    def stop(self) -> None:
        """Tell the listeners that Home Assistant is stopping."""
        listeners, self.stop_listeners[:] = list(self.stop_listeners), []
        for listener in listeners:
            listener(None)

    async def async_add_executor_job(self, func: Callable[..., _T], *args: Any) -> _T:
        return func(*args)

    def async_create_task(self, coro: Any, *_: Any, **__: Any) -> asyncio.Task:
        return asyncio.get_running_loop().create_task(coro)

    def async_create_background_task(self, coro: Any, *_: Any, **__: Any) -> asyncio.Task:
        return asyncio.get_running_loop().create_task(coro)


class _FakeRegistry:
    """Device and area registry with nothing in it unless a test adds it."""

    def __init__(self) -> None:
        self.devices: dict[Any, Any] = {}
        self.areas: dict[str, Any] = {}
        self.by_id: dict[str, Any] = {}

    def async_get(self, device_id: str) -> Any:
        return self.by_id.get(device_id)

    def async_get_device(self, *, connections: set) -> Any:
        return next((d for c in connections if (d := self.devices.get(c))), None)

    def async_get_area(self, area_id: str) -> Any:
        return self.areas.get(area_id)
