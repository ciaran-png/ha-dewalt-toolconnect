"""Config flow for DEWALT Tool Connect."""

from __future__ import annotations

import asyncio
import logging
from typing import Any
import uuid

from bleak.exc import BleakCharacteristicNotFoundError, BleakError
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import (
    BluetoothCallbackMatcher,
    BluetoothScanningMode,
    BluetoothServiceInfoBleak,
)
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    COMMISSION_BUTTON_WAIT_SECONDS,
    COMMISSION_CONFIRM_SECONDS,
    CONF_ADDRESS,
    CONF_BEACON_UUID,
    CONF_CLEAR_PASSWORD,
    CONF_PASSWORD,
    CONF_PTI,
    CONNECT_MAX_ATTEMPTS,
    DOMAIN,
    GATT_SESSION_TIMEOUT_SECONDS,
    VERIFIED_GATT_PTI_CODES,
)
from .gatt import commission_tag_rev1, generate_owner_password, read_commissioned_rev1
from .models import decode_manufacturer_data, normalize_password, tag_title
from .parser import ToolConnectAdvertisement

try:  # Home Assistant 2026.11 ships probatio, a drop-in for voluptuous.
    import probatio as vol
except ImportError:  # Older cores.
    import voluptuous as vol

_LOGGER = logging.getLogger(__name__)

PASSWORD_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))

MENU_PASSWORD = "password"
MENU_COMMISSION = "commission"
MENU_PASSIVE_ONLY = "passive_only"

ABORT_ALREADY_COMMISSIONED = "already_commissioned"


def setup_menu_options(adv: ToolConnectAdvertisement) -> list[str]:
    """Return the setup choices that make sense for this tag."""
    if adv.pti_code not in VERIFIED_GATT_PTI_CODES:
        # No verified GATT path: passive sensors only.
        return [MENU_PASSIVE_ONLY]
    if adv.is_commissioned:
        return [MENU_PASSWORD, MENU_PASSIVE_ONLY]
    return [MENU_COMMISSION, MENU_PASSWORD, MENU_PASSIVE_ONLY]


class DewaltToolConnectConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for DEWALT Tool Connect."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the flow."""
        self._discovery_info: BluetoothServiceInfoBleak | None = None
        self._adv: ToolConnectAdvertisement | None = None
        self._discovered: dict[
            str, tuple[BluetoothServiceInfoBleak, ToolConnectAdvertisement]
        ] = {}
        # Made once per flow and reused on every commissioning attempt.
        self._password: str | None = None
        self._beacon_uuid: uuid.UUID | None = None
        # True once this flow has started the commissioning writes.
        self._writes_attempted = False

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return DewaltToolConnectOptionsFlow()

    @property
    def _title(self) -> str:
        assert self._adv is not None
        return tag_title(self._adv)

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle a tag found by Bluetooth discovery."""
        adv = decode_manufacturer_data(discovery_info.manufacturer_data)
        if adv is None:
            return self.async_abort(reason="not_supported")
        # Key by the MAC inside the advert, not the advertising address.
        await self.async_set_unique_id(adv.embedded_mac)
        self._abort_if_unique_id_configured(
            updates={CONF_ADDRESS: discovery_info.address}
        )
        self._discovery_info = discovery_info
        self._adv = adv
        self.context["title_placeholders"] = {"name": self._title}
        return await self.async_step_setup()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user pick one of the tags Home Assistant can hear."""
        if user_input is not None:
            mac = user_input[CONF_ADDRESS]
            await self.async_set_unique_id(mac, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            self._discovery_info, self._adv = self._discovered[mac]
            return await self.async_step_setup()

        current_ids = self._async_current_ids(include_ignore=False)
        for info in bluetooth.async_discovered_service_info(self.hass, False):
            adv = decode_manufacturer_data(info.manufacturer_data)
            if adv is None:
                continue
            mac = adv.embedded_mac
            if mac in current_ids or mac in self._discovered:
                continue
            self._discovered[mac] = (info, adv)

        if not self._discovered:
            return self.async_abort(reason="no_devices_found")

        choices = {mac: tag_title(adv) for mac, (_, adv) in self._discovered.items()}
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_ADDRESS): vol.In(choices)}),
        )

    async def async_step_setup(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Offer password entry, local commissioning, or passive only."""
        assert self._adv is not None
        return self.async_show_menu(
            step_id="setup",
            menu_options=setup_menu_options(self._adv),
            description_placeholders={"name": self._title},
        )

    async def async_step_password(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Take the existing owner password of a commissioned tag."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                password = normalize_password(user_input[CONF_PASSWORD])
            except ValueError:
                errors[CONF_PASSWORD] = "invalid_password"
            else:
                return self._create_entry({CONF_PASSWORD: password})
        return self.async_show_form(
            step_id="password",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): PASSWORD_SELECTOR}),
            errors=errors,
            description_placeholders={"name": self._title},
        )

    async def async_step_passive_only(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add the tag with passive sensors only and no password."""
        return self._create_entry({})

    async def async_step_commission(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Commission a factory tag locally, with no cloud account.

        Runs the verified sequence from docs/02 section 3A through
        gatt.commission_tag_rev1. The owner password and beacon UUID are made
        once per flow, so a retry writes the same password again.
        """
        assert self._adv is not None and self._discovery_info is not None
        errors: dict[str, str] = {}
        if user_input is not None:
            result = await self._async_commission()
            if result is True:
                return self._create_commissioned_entry()
            if result == ABORT_ALREADY_COMMISSIONED:
                return self.async_abort(reason=ABORT_ALREADY_COMMISSIONED)
            errors["base"] = str(result)
        return self.async_show_form(
            step_id="commission",
            data_schema=vol.Schema({}),
            errors=errors,
            description_placeholders={
                "name": self._title,
                "wait": str(COMMISSION_BUTTON_WAIT_SECONDS),
            },
        )

    def _last_advert(self) -> ToolConnectAdvertisement | None:
        """Return the newest cached Tool Connect advert from this tag."""
        assert self._adv is not None and self._discovery_info is not None
        info = bluetooth.async_last_service_info(
            self.hass, self._discovery_info.address, connectable=False
        )
        if info is None:
            return None
        return decode_manufacturer_data(info.manufacturer_data, self._adv.embedded_mac)

    async def _async_commission(self) -> bool | str:
        """Commission the tag.

        Returns True when the tag is commissioned with this flow's password,
        ABORT_ALREADY_COMMISSIONED when it was commissioned by someone else,
        or an error key. Nothing is written to a tag that reports it is
        already commissioned.
        """
        assert self._adv is not None and self._discovery_info is not None
        address = self._discovery_info.address
        mac = self._adv.embedded_mac
        if self._password is None:
            self._password = generate_owner_password()
            self._beacon_uuid = uuid.uuid4()

        # The menu was built from the discovery advert, which can be old.
        # Check the newest one before waiting for a button press.
        if (last := self._last_advert()) is not None and last.is_commissioned:
            # If this flow already wrote its password, the commissioned state
            # is the result of that earlier attempt whose reply was lost.
            return True if self._writes_attempted else ABORT_ALREADY_COMMISSIONED

        def _button_held(service_info: BluetoothServiceInfoBleak) -> bool:
            adv = decode_manufacturer_data(service_info.manufacturer_data, mac)
            return (
                adv is not None and adv.is_button_pressed and not adv.is_commissioned
            )

        try:
            await bluetooth.async_process_advertisements(
                self.hass,
                _button_held,
                BluetoothCallbackMatcher(address=address, connectable=False),
                BluetoothScanningMode.PASSIVE,
                COMMISSION_BUTTON_WAIT_SECONDS,
            )
        except TimeoutError:
            return "no_button_press"

        ble_device = bluetooth.async_ble_device_from_address(
            self.hass, address, connectable=True
        )
        if ble_device is None:
            return "not_connectable"

        try:
            # docs/02 step A1 bonds the tag. pair=True asks the backend to bond.
            client = await establish_connection(
                BleakClientWithServiceCache,
                ble_device,
                self._title,
                max_attempts=CONNECT_MAX_ATTEMPTS,
                pair=True,
            )
        except (BleakError, TimeoutError):
            _LOGGER.debug("Could not connect to %s for commissioning", self._title)
            return "cannot_connect"

        wrote = False
        try:
            async with asyncio.timeout(GATT_SESSION_TIMEOUT_SECONDS):
                # Read c402 before any write. 01 or an unknown value means
                # no writes. A lost link, a timeout or a missing c402 also
                # means no writes.
                try:
                    state = await read_commissioned_rev1(client)
                except BleakCharacteristicNotFoundError:
                    raise
                except BleakError as err:
                    if not client.is_connected:
                        raise
                    # The tag answered but refused the read. Seen through an
                    # ESPHome proxy: a factory tag refuses c402 with GATT
                    # error 8 (insufficient authorization). The advert that
                    # opened this session reported "not commissioned" with the
                    # button held, which is the same fact, so go on.
                    _LOGGER.debug(
                        "c402 read refused for %s (%s); the advert reported not "
                        "commissioned with the button held",
                        self._title,
                        err,
                    )
                    state = False
                if state is None:
                    _LOGGER.debug("Commissioned state of %s is unknown", self._title)
                    return "status_unreadable"
                if state:
                    return True if self._writes_attempted else ABORT_ALREADY_COMMISSIONED
                wrote = self._writes_attempted = True
                await commission_tag_rev1(
                    client, self._password, beacon_uuid=self._beacon_uuid
                )
            return True
        except (BleakError, TimeoutError) as err:
            _LOGGER.debug(
                "Commissioning session failed for %s: %s: %s",
                self._title,
                type(err).__name__,
                err,
                exc_info=True,
            )
            if not wrote:
                return "status_unreadable"
        finally:
            try:
                await client.disconnect()
            except (BleakError, TimeoutError):
                _LOGGER.debug("Disconnect after commissioning failed for %s", self._title)

        # Writes were sent and something failed. The final c402 = 01 write
        # may still have landed with its reply lost, so watch the adverts.
        if await self._async_wait_for_commissioned(address, mac):
            return True
        return "commission_failed"

    async def _async_wait_for_commissioned(self, address: str, mac: str) -> bool:
        """Return True if the tag advertises the commissioned bit soon."""

        def _commissioned(service_info: BluetoothServiceInfoBleak) -> bool:
            adv = decode_manufacturer_data(service_info.manufacturer_data, mac)
            return adv is not None and adv.is_commissioned

        try:
            await bluetooth.async_process_advertisements(
                self.hass,
                _commissioned,
                BluetoothCallbackMatcher(address=address, connectable=False),
                BluetoothScanningMode.PASSIVE,
                COMMISSION_CONFIRM_SECONDS,
            )
        except TimeoutError:
            return False
        return True

    @callback
    def _create_commissioned_entry(self) -> ConfigFlowResult:
        """Create the entry and show the new owner password once.

        The entry exists before the user sees the password, so closing the
        dialog does not lose it.
        """
        assert self._password is not None and self._beacon_uuid is not None
        return self._create_entry(
            {CONF_PASSWORD: self._password, CONF_BEACON_UUID: str(self._beacon_uuid)},
            description="commissioned",
            description_placeholders={"name": self._title, "password": self._password},
        )

    @callback
    def _create_entry(
        self,
        extra: dict[str, str],
        description: str | None = None,
        description_placeholders: dict[str, str] | None = None,
    ) -> ConfigFlowResult:
        assert self._adv is not None and self._discovery_info is not None
        data = {
            CONF_ADDRESS: self._discovery_info.address,
            CONF_PTI: self._adv.pti_code,
            **extra,
        }
        return self.async_create_entry(
            title=self._title,
            data=data,
            description=description,
            description_placeholders=description_placeholders,
        )


class DewaltToolConnectOptionsFlow(OptionsFlow):
    """Change or clear the stored owner password."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the owner password."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data = dict(self.config_entry.data)
            raw = user_input.get(CONF_PASSWORD) or ""
            if user_input.get(CONF_CLEAR_PASSWORD):
                data.pop(CONF_PASSWORD, None)
            elif raw.strip():
                try:
                    data[CONF_PASSWORD] = normalize_password(raw)
                except ValueError:
                    errors[CONF_PASSWORD] = "invalid_password"
            if not errors:
                old_data = dict(self.config_entry.data)
                if data != old_data:
                    self.hass.config_entries.async_update_entry(
                        self.config_entry, data=data
                    )
                if (CONF_PASSWORD in data) != (CONF_PASSWORD in old_data):
                    # The Identify button exists only while a password is stored.
                    self.hass.config_entries.async_schedule_reload(
                        self.config_entry.entry_id
                    )
                return self.async_create_entry(data={})

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_PASSWORD): PASSWORD_SELECTOR,
                    vol.Optional(CONF_CLEAR_PASSWORD, default=False): bool,
                }
            ),
            errors=errors,
            description_placeholders={
                "has_password": "yes" if self.config_entry.data.get(CONF_PASSWORD) else "no"
            },
        )
