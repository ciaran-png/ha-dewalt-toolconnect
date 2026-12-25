"""Config flow for DEWALT Tool Connect."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
import contextlib
import logging
import time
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
    SOURCE_IMPORT,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CALLBACK_TYPE, Event, callback
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .card_setup import NOT_NOW, async_dashboard_choices, async_finish_card, pick_default
from .const import (
    COMMISSION_BUTTON_WAIT_SECONDS,
    COMMISSION_CONFIRM_SECONDS,
    CONF_ADDRESS,
    CONF_BEACON_UUID,
    CONF_PASSWORD,
    CONF_PTI,
    CONNECT_MAX_ATTEMPTS,
    DOMAIN,
    GATT_SESSION_TIMEOUT_SECONDS,
    VERIFIED_GATT_PTI_CODES,
)
from .coordinator import button_hold_is_old, scanner_display_name
from .gatt import (
    clear_service_cache,
    commission_tag_rev1,
    connected_receiver,
    error_text,
    generate_owner_password,
    read_commissioned_rev1,
)
from .models import decode_manufacturer_data, normalize_password, tag_title
from .parser import SBD_COMPANY_ID, ToolConnectAdvertisement

try:  # Home Assistant 2026.11 ships probatio, a drop-in for voluptuous.
    import probatio as vol
except ImportError:  # Older cores.
    import voluptuous as vol

_LOGGER = logging.getLogger(__name__)

PASSWORD_SELECTOR = TextSelector(
    TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="off")
)

MENU_PASSWORD = "password"
MENU_COMMISSION = "commission"
MENU_PASSIVE_ONLY = "passive_only"

ABORT_ALREADY_COMMISSIONED = "already_commissioned"

CARD_TYPE = "custom:dewalt-tag-card"
CONF_DASHBOARD = "dashboard"

BLUETOOTH_SETUP_URL = (
    "https://my.home-assistant.io/redirect/config_flow_start/?domain=bluetooth"
)
# How long Add integration listens for a tag when none has been heard yet.
SEARCH_SECONDS = 30
# How often the wait for a button hold looks at Home Assistant's advert cache.
BUTTON_CACHE_CHECK_SECONDS = 1

# The reason line on the "setup did not finish" screen. Menus cannot carry
# translated errors, so the English line goes in as a placeholder.
FAILURE_REASONS: dict[str, str] = {
    "no_button_press": "The tag did not see a button hold in time. Hold it for a full 5 seconds.",
    "not_connectable": (
        "No Bluetooth adapter or proxy that can connect is close to this tag. "
        "Move the tag closer to one, or add an ESPHome Bluetooth proxy nearby."
    ),
    "cannot_connect": "Could not connect to the tag. Move it closer to a Bluetooth proxy and try again.",
    "status_unreadable": "Could not tell if the tag was set up before, so nothing was written. Try again.",
    "commission_failed": "Setup did not finish. Try again. The same password is used each time.",
}


def setup_menu_options(adv: ToolConnectAdvertisement) -> list[str]:
    """Return the setup choices that make sense for this tag."""
    if adv.pti_code not in VERIFIED_GATT_PTI_CODES:
        # No verified GATT path: passive sensors only.
        return [MENU_PASSIVE_ONLY]
    if adv.is_commissioned:
        return [MENU_PASSWORD, MENU_PASSIVE_ONLY]
    # A factory tag has no password yet, so there is nothing to enter.
    return [MENU_COMMISSION, MENU_PASSIVE_ONLY]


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
        self._stop_listener: CALLBACK_TYPE | None = None
        self._search_task: asyncio.Task[None] | None = None
        self._button_task: asyncio.Task[str | None] | None = None
        self._write_task: asyncio.Task[bool | str] | None = None
        self._failure: str = "commission_failed"
        self._removed = False
        self._writer: asyncio.Task[bool | str] | None = None
        self._entry_created = False
        self._import_sent = False
        # Monotonic time the last write session ended, for advert freshness.
        self._writes_ended: float | None = None
        # Dashboards offered for the card (asked once, first setup only), the
        # one picked, and the step to go back to after the question.
        self._card_choices: list[tuple[str, str]] | None = None
        self._card_dashboard: str | None = None
        self._after_card: tuple[str, dict[str, Any] | None] | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return DewaltToolConnectOptionsFlow()

    @property
    def _title(self) -> str:
        assert self._adv is not None
        return tag_title(self._adv)

    @callback
    def _use_tag(
        self, info: BluetoothServiceInfoBleak, adv: ToolConnectAdvertisement
    ) -> None:
        self._discovery_info = info
        self._adv = adv
        self.context["title_placeholders"] = {"name": tag_title(adv)}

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
        self._use_tag(discovery_info, adv)
        return await self.async_step_setup()

    @callback
    def _collect_heard_tags(self) -> None:
        current_ids = self._async_current_ids(include_ignore=False)
        for info in bluetooth.async_discovered_service_info(self.hass, False):
            adv = decode_manufacturer_data(info.manufacturer_data)
            if adv is None:
                continue
            mac = adv.embedded_mac
            if mac in current_ids or mac in self._discovered:
                continue
            self._discovered[mac] = (info, adv)

    async def _async_pick(self, mac: str) -> ConfigFlowResult:
        await self.async_set_unique_id(mac, raise_on_progress=False)
        self._abort_if_unique_id_configured()
        self._use_tag(*self._discovered[mac])
        return await self.async_step_setup()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick a tag. Skip the list when only one tag is heard."""
        if user_input is not None:
            return await self._async_pick(user_input[CONF_ADDRESS])

        if bluetooth.async_scanner_count(self.hass, connectable=False) == 0:
            return self.async_abort(
                reason="no_bluetooth", description_placeholders={"url": BLUETOOTH_SETUP_URL}
            )

        self._collect_heard_tags()
        if not self._discovered:
            return await self.async_step_searching()
        if len(self._discovered) == 1:
            return await self._async_pick(next(iter(self._discovered)))

        choices = {mac: tag_title(adv) for mac, (_, adv) in self._discovered.items()}
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_ADDRESS): vol.In(choices)}),
        )

    async def async_step_searching(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Listen for a while when no tag has been heard yet."""
        if self._search_task is None:
            self._search_task = self.hass.async_create_task(self._async_search())
        if not self._search_task.done():
            return self.async_show_progress(
                step_id="searching",
                progress_action="searching",
                progress_task=self._search_task,
            )
        self._search_task = None
        self._collect_heard_tags()
        if not self._discovered:
            return self.async_show_progress_done(next_step_id="nothing_found")
        return self.async_show_progress_done(next_step_id="user")

    async def async_step_nothing_found(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Stop after listening without hearing a tag."""
        return self.async_abort(reason="no_devices_found")

    async def _async_search(self) -> None:
        current_ids = self._async_current_ids(include_ignore=False)

        def _new_tag(info: BluetoothServiceInfoBleak) -> bool:
            adv = decode_manufacturer_data(info.manufacturer_data)
            return adv is not None and adv.embedded_mac not in current_ids

        with contextlib.suppress(TimeoutError):
            await bluetooth.async_process_advertisements(
                self.hass,
                _new_tag,
                BluetoothCallbackMatcher(manufacturer_id=SBD_COMPANY_ID, connectable=False),
                BluetoothScanningMode.PASSIVE,
                SEARCH_SECONDS,
            )

    async def async_step_setup(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Offer the choices that fit this tag."""
        assert self._adv is not None
        options = setup_menu_options(self._adv)
        if options == [MENU_PASSIVE_ONLY]:
            return await self.async_step_confirm()
        return self.async_show_menu(
            step_id="setup" if self._adv.is_commissioned else "setup_new",
            menu_options=options,
            description_placeholders={"name": self._title},
        )

    async def async_step_setup_new(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Menu for a tag that has never been set up."""
        return await self.async_step_setup()

    async def async_step_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add a model that only has passive sensors."""
        if user_input is not None:
            if (ask := await self._async_ask_card("confirm", {})) is not None:
                return ask
            return self._create_entry({}, description="ready_passive")
        return self.async_show_form(
            step_id="confirm",
            data_schema=vol.Schema({}),
            description_placeholders={"name": self._title},
        )

    async def async_step_password(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Take the password of a tag that was set up before."""
        if user_input is None and (ask := await self._async_ask_card("password")) is not None:
            return ask
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                password = normalize_password(user_input[CONF_PASSWORD])
            except ValueError:
                errors[CONF_PASSWORD] = "invalid_password"
            else:
                return self._create_entry({CONF_PASSWORD: password}, description="ready")
        return self.async_show_form(
            step_id="password",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): PASSWORD_SELECTOR}),
            errors=errors,
            description_placeholders={"name": self._title},
        )

    async def async_step_passive_only(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add the tag with its sensors only and no password."""
        if self._writes_attempted and self._password is not None:
            # A failed attempt may still have set the tag up with this flow's
            # password. Keep it, or nobody could ever set the tag up again.
            # Say the tag took it only if the tag has said so since.
            return self._create_commissioned_entry(accepted=self._precheck() is True)
        if (ask := await self._async_ask_card("passive_only")) is not None:
            return ask
        return self._create_entry({}, description="ready_passive")

    async def async_step_commission(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Explain the button hold, then wait for it on Next."""
        assert self._adv is not None and self._discovery_info is not None
        if user_input is None:
            # Asked before the button hold, so nothing waits between the
            # password write and the entry that keeps it.
            if (ask := await self._async_ask_card("commission")) is not None:
                return ask
            return self.async_show_form(
                step_id="commission",
                data_schema=vol.Schema({}),
                description_placeholders={"name": self._title},
            )
        if self._password is None:
            self._password = generate_owner_password()
            self._beacon_uuid = uuid.uuid4()
        precheck = self._precheck()
        if precheck is True:
            return self._create_commissioned_entry()
        if precheck == ABORT_ALREADY_COMMISSIONED:
            return self.async_abort(reason=ABORT_ALREADY_COMMISSIONED)
        return await self.async_step_wait_for_button()

    async def async_step_wait_for_button(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Wait, with a countdown, for the tag to report its button held."""
        if self._button_task is None:
            self._button_task = self.hass.async_create_task(self._async_button_countdown())
        if not self._button_task.done():
            return self.async_show_progress(
                step_id="wait_for_button",
                progress_action="wait_for_button",
                progress_task=self._button_task,
                description_placeholders={
                    "name": self._title,
                    "wait": str(COMMISSION_BUTTON_WAIT_SECONDS),
                },
            )
        task, self._button_task = self._button_task, None
        if (error := task.result()) is not None:
            self._failure = error
            return self.async_show_progress_done(next_step_id="commission_failed")
        return self.async_show_progress_done(next_step_id="writing")

    async def _async_button_countdown(self) -> str | None:
        """Wait for the hold and move the progress bar as time runs out."""

        async def _tick() -> None:
            for second in range(COMMISSION_BUTTON_WAIT_SECONDS):
                self.async_update_progress(second / COMMISSION_BUTTON_WAIT_SECONDS)
                await asyncio.sleep(1)

        ticker = self.hass.async_create_task(_tick())
        try:
            return await self._async_wait_for_button()
        finally:
            ticker.cancel()

    async def async_step_writing(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Write the password to the tag."""
        if self._write_task is None:
            # The writes run in their own task. Closing the dialog cancels
            # only the waiting wrapper, never a write halfway through.
            writer = self.hass.async_create_background_task(
                self._async_write(), f"{DOMAIN} commission {self._title}"
            )
            self._writer = writer
            if self._stop_listener is None:
                self._stop_listener = self.hass.bus.async_listen_once(
                    EVENT_HOMEASSISTANT_STOP, self._hass_stopping
                )
            writer.add_done_callback(self._writer_done)
            self._write_task = self.hass.async_create_task(_await_shielded(writer))
        if not self._write_task.done():
            return self.async_show_progress(
                step_id="writing",
                progress_action="writing",
                progress_task=self._write_task,
                description_placeholders={"name": self._title},
            )
        task, self._write_task = self._write_task, None
        result = task.result()
        if result is True:
            return self.async_show_progress_done(next_step_id="finish")
        if result == ABORT_ALREADY_COMMISSIONED:
            return self.async_show_progress_done(next_step_id="already_commissioned")
        self._failure = str(result)
        return self.async_show_progress_done(next_step_id="commission_failed")

    @callback
    def _writer_done(self, writer: asyncio.Task[bool | str]) -> None:
        """Save the password if the dialog closed while the writes ran."""
        self._writes_ended = bluetooth.MONOTONIC_TIME()
        if self._removed:
            if not writer.cancelled():
                self._async_save_written_password()
            self._stop_listening_for_stop()

    @callback
    def _hass_stopping(self, _event: Event) -> None:
        """Save the password before Home Assistant stops.

        Home Assistant cancels a write still running and drops the dialog, so
        neither would save it. Entries added now are still written to disk.
        """
        self._stop_listener = None
        self._async_save_written_password()

    @callback
    def _stop_listening_for_stop(self) -> None:
        if self._stop_listener is not None:
            self._stop_listener()
            self._stop_listener = None

    @callback
    def _async_save_written_password(self) -> None:
        """Keep this flow's password once writes were sent and no entry holds it.

        The tag may now expect this password. Losing it would lock the user
        out of Find it until the tag is reset, so it goes into an entry
        through the import step.
        """
        if not self._writes_attempted or self._entry_created or self._import_sent:
            return
        writer = self._writer
        finished = (
            writer is not None
            and writer.done()
            and not writer.cancelled()
            and writer.exception() is None
            and writer.result() is True
        )
        if not finished and self._unset_since_writes():
            # The writes did not finish and the tag, heard after they ended,
            # still says it is not set up, so it does not expect this
            # password. Nothing to keep.
            return
        assert self._password is not None and self._beacon_uuid is not None
        assert self._adv is not None and self._discovery_info is not None
        self._import_sent = True
        self.hass.async_create_task(
            self.hass.config_entries.flow.async_init(
                DOMAIN,
                context={"source": SOURCE_IMPORT},
                data={
                    CONF_ADDRESS: self._discovery_info.address,
                    CONF_PTI: self._adv.pti_code,
                    CONF_PASSWORD: self._password,
                    CONF_BEACON_UUID: str(self._beacon_uuid),
                    "unique_id": self._adv.embedded_mac,
                    "title": self._title,
                },
            )
        )

    @callback
    def _unset_since_writes(self) -> bool:
        """Return True if an advert heard after the writes ended says "not set up".

        An older advert proves nothing: the last write may have landed with
        its reply lost.
        """
        assert self._adv is not None and self._discovery_info is not None
        if self._writes_ended is None:
            return False
        info = bluetooth.async_last_service_info(
            self.hass, self._discovery_info.address, connectable=False
        )
        if info is None or getattr(info, "time", 0.0) <= self._writes_ended:
            return False
        adv = decode_manufacturer_data(info.manufacturer_data, self._adv.embedded_mac)
        return adv is not None and not adv.is_commissioned

    async def async_step_import(self, import_data: dict[str, Any]) -> ConfigFlowResult:
        """Keep a tag this integration wrote a password to after its dialog closed."""
        data = dict(import_data)
        await self.async_set_unique_id(data.pop("unique_id"), raise_on_progress=False)
        existing = self.hass.config_entries.async_entry_for_domain_unique_id(
            DOMAIN, self.unique_id
        )
        if existing is not None and not existing.data.get(CONF_PASSWORD):
            # Added with sensors only meanwhile: give it the password the tag
            # now expects. A saved password is never replaced here.
            self._abort_if_unique_id_configured(
                updates={
                    CONF_PASSWORD: data[CONF_PASSWORD],
                    CONF_BEACON_UUID: data[CONF_BEACON_UUID],
                }
            )
        self._abort_if_unique_id_configured()
        title = data.pop("title")
        return self.async_create_entry(title=title, data=data)

    @callback
    def async_remove(self) -> None:
        """Note that the dialog went away, and keep a written password.

        A write still running saves it when it ends (see _writer_done). A
        write that already ended, for example on the "Setup did not finish"
        screen or just before the done screen, saves it now.
        """
        self._removed = True
        if self._writer is None or self._writer.done():
            self._async_save_written_password()
            self._stop_listening_for_stop()

    async def _async_ask_card(
        self, then: str, then_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult | None:
        """Ask once, in a first setup, whether to add the card to a dashboard.

        Returns None (go on without asking) after any password write was
        attempted, outside a first setup, when it was asked already, or when
        no dashboard can take the card.
        """
        if (
            self._card_choices is not None
            or self._writes_attempted
            or self.context.get("source") not in ("bluetooth", "user")
        ):
            return None
        try:
            self._card_choices = await async_dashboard_choices(self.hass)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Could not list dashboards for the card", exc_info=True)
            self._card_choices = []
        if not self._card_choices:
            return None
        self._after_card = (then, then_input)
        return await self.async_step_add_card()

    async def async_step_add_card(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Optional: put the tag's card on a dashboard once it is added."""
        assert self._card_choices and self._after_card is not None
        if user_input is not None:
            self._card_dashboard = user_input[CONF_DASHBOARD]
            step, step_input = self._after_card
            return await getattr(self, f"async_step_{step}")(step_input)
        options = [SelectOptionDict(value=key, label=title) for key, title in self._card_choices]
        options.append(SelectOptionDict(value=NOT_NOW, label="Not now"))
        return self.async_show_form(
            step_id="add_card",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_DASHBOARD, default=pick_default(self._card_choices)
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=options,
                            mode=SelectSelectorMode.LIST,
                            translation_key="add_card",
                        )
                    )
                }
            ),
            # Last only when the entry is created right after it.
            last_step=self._after_card[0] in ("confirm", "passive_only"),
            description_placeholders={"name": self._title},
        )

    async def async_on_create_entry(self, result: ConfigFlowResult) -> ConfigFlowResult:
        """The entry is set up and its device exists: add the card if asked.

        Runs after the entry that keeps any password is saved. Never raises,
        so the done screen with the password always shows.
        """
        try:
            return await async_finish_card(self.hass, result, self._card_dashboard, CARD_TYPE)
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Could not add the card", exc_info=True)
            return result

    async def async_step_finish(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Create the entry and show the new password."""
        return self._create_commissioned_entry()

    async def async_step_already_commissioned(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Stop without writing: someone else set this tag up."""
        return self.async_abort(reason=ABORT_ALREADY_COMMISSIONED)

    async def async_step_commission_failed(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Say what went wrong and offer a retry."""
        return self.async_show_menu(
            step_id="commission_failed",
            menu_options=[MENU_COMMISSION, MENU_PASSIVE_ONLY],
            description_placeholders={
                "name": self._title,
                "reason": FAILURE_REASONS.get(self._failure, FAILURE_REASONS["commission_failed"]),
            },
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start when the tag refused the saved password."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the right password."""
        return await self._async_password_update("reauth_confirm", self._get_reauth_entry(), user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the saved password."""
        return await self._async_password_update(
            "reconfigure", self._get_reconfigure_entry(), user_input
        )

    async def _async_password_update(
        self, step_id: str, entry: ConfigEntry, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if entry.data.get(CONF_PTI) not in VERIFIED_GATT_PTI_CODES:
            return self.async_abort(reason="no_password_needed")
        if user_input is not None:
            try:
                password = normalize_password(user_input[CONF_PASSWORD])
            except ValueError:
                errors[CONF_PASSWORD] = "invalid_password"
            else:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: password}
                )
        return self.async_show_form(
            step_id=step_id,
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): PASSWORD_SELECTOR}),
            errors=errors,
            description_placeholders={"name": entry.title},
        )

    async def _async_commission(self) -> bool | str:
        """Run one whole attempt: check, wait for the hold, write.

        Returns True when the tag is set up with this flow's password,
        ABORT_ALREADY_COMMISSIONED when someone else set it up, or an error
        key. Nothing is written to a tag that reports it is set up already.
        """
        if self._password is None:
            self._password = generate_owner_password()
            self._beacon_uuid = uuid.uuid4()
        if (precheck := self._precheck()) is not None:
            return precheck
        if (error := await self._async_wait_for_button()) is not None:
            return error
        return await self._async_write()

    def _precheck(self) -> bool | str | None:
        """Look at the newest advert before waiting for a button press.

        The menu was built from the discovery advert, which can be old.
        """
        if (last := self._last_advert()) is not None and last.is_commissioned:
            # If this flow already wrote its password, the set-up state is the
            # result of that earlier attempt whose reply was lost.
            return True if self._writes_attempted else ABORT_ALREADY_COMMISSIONED
        return None

    async def _async_wait_for_button(self) -> str | None:
        """Return None once the tag reports its button held, else an error key."""
        assert self._adv is not None and self._discovery_info is not None
        mac = self._adv.embedded_mac

        def _button_held(service_info: BluetoothServiceInfoBleak) -> bool:
            adv = decode_manufacturer_data(service_info.manufacturer_data, mac)
            return (
                adv is not None
                and adv.is_button_pressed
                and not adv.is_commissioned
                # Home Assistant replays its cached advert at once.
                and not button_hold_is_old(service_info)
            )

        address = self._discovery_info.address
        adverts = self.hass.async_create_task(
            bluetooth.async_process_advertisements(
                self.hass,
                _button_held,
                BluetoothCallbackMatcher(address=address, connectable=False),
                BluetoothScanningMode.PASSIVE,
                COMMISSION_BUTTON_WAIT_SECONDS,
            )
        )
        try:
            while not adverts.done():
                # Home Assistant calls back only when the advert changes. When
                # the last frame it heard was an old hold, a new hold sends the
                # same frame, which updates the cache and nothing else.
                last = bluetooth.async_last_service_info(self.hass, address, connectable=False)
                if last is not None and _button_held(last):
                    break
                await asyncio.wait({adverts}, timeout=BUTTON_CACHE_CHECK_SECONDS)
            else:
                adverts.result()
        except TimeoutError:
            _LOGGER.debug("No button hold heard from %s in time", self._title)
            return "no_button_press"
        finally:
            adverts.cancel()
        _LOGGER.debug("Button hold heard from %s", self._title)
        return None

    def _last_advert(self) -> ToolConnectAdvertisement | None:
        """Return the newest cached Tool Connect advert from this tag."""
        assert self._adv is not None and self._discovery_info is not None
        info = bluetooth.async_last_service_info(
            self.hass, self._discovery_info.address, connectable=False
        )
        if info is None:
            return None
        return decode_manufacturer_data(info.manufacturer_data, self._adv.embedded_mac)

    async def _async_write(self) -> bool | str:
        """Connect, check the tag once more, and write this flow's password.

        Returns True, ABORT_ALREADY_COMMISSIONED, or an error key.
        """
        assert self._adv is not None and self._discovery_info is not None
        assert self._password is not None
        address = self._discovery_info.address
        mac = self._adv.embedded_mac
        ble_device = bluetooth.async_ble_device_from_address(
            self.hass, address, connectable=True
        )
        if ble_device is None:
            _LOGGER.debug("No receiver that can connect hears %s", self._title)
            return "not_connectable"

        last = bluetooth.async_last_service_info(self.hass, address, connectable=False)
        _LOGGER.debug(
            "Connecting to %s for commissioning, last heard by %s",
            self._title,
            scanner_display_name(self.hass, last.source) if last is not None else None,
        )
        started = time.monotonic()
        try:
            # docs/02 step A1 bonds the tag. pair=True asks the backend to bond.
            client = await establish_connection(
                BleakClientWithServiceCache,
                ble_device,
                self._title,
                max_attempts=CONNECT_MAX_ATTEMPTS,
                pair=True,
            )
        except (BleakError, TimeoutError) as err:
            _LOGGER.debug(
                "Could not connect to %s for commissioning after %.1f s: %s",
                self._title,
                time.monotonic() - started,
                error_text(err),
            )
            return "cannot_connect"
        _LOGGER.debug(
            "Connected to %s through %s in %.1f s",
            self._title,
            connected_receiver(client),
            time.monotonic() - started,
        )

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
                    _LOGGER.debug("%s reports it is set up already (c402)", self._title)
                    return True if self._writes_attempted else ABORT_ALREADY_COMMISSIONED
                wrote = self._writes_attempted = True
                # An advert heard after an earlier try says nothing about this one.
                self._writes_ended = None
                await commission_tag_rev1(
                    client, self._password, beacon_uuid=self._beacon_uuid
                )
            _LOGGER.debug("%s acknowledged every commissioning write", self._title)
            return True
        except (BleakError, TimeoutError) as err:
            _LOGGER.debug(
                "Commissioning session failed for %s: %s: %s",
                self._title,
                type(err).__name__,
                err,
                exc_info=True,
            )
            if isinstance(err, BleakCharacteristicNotFoundError):
                await clear_service_cache(client)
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
            _LOGGER.debug("%s advertised that it is set up after all", self._title)
            return True
        _LOGGER.debug("%s has not advertised that it is set up", self._title)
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
    def _create_commissioned_entry(self, accepted: bool = True) -> ConfigFlowResult:
        """Create the entry and show the new owner password once.

        The entry exists before the user sees the password, so closing the
        dialog does not lose it. The done screen says the tag accepted the
        settings, or, when accepted is False, that this is not known.
        """
        assert self._password is not None and self._beacon_uuid is not None
        return self._create_entry(
            {CONF_PASSWORD: self._password, CONF_BEACON_UUID: str(self._beacon_uuid)},
            description="commissioned" if accepted else "commissioned_unconfirmed",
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
        self._entry_created = True
        return self.async_create_entry(
            title=self._title,
            data=data,
            description=description,
            description_placeholders=description_placeholders,
        )


class DewaltToolConnectOptionsFlow(OptionsFlow):
    """Change or remove the saved password."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show what can be changed."""
        if self.config_entry.data.get(CONF_PTI) not in VERIFIED_GATT_PTI_CODES:
            return self.async_abort(reason="no_options")
        options = ["change_password"]
        if self.config_entry.data.get(CONF_PASSWORD):
            options.append("remove_password")
        return self.async_show_menu(
            step_id="init",
            menu_options=options,
            description_placeholders={"name": self.config_entry.title},
        )

    async def async_step_change_password(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Save a new password."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                password = normalize_password(user_input.get(CONF_PASSWORD) or "")
            except ValueError:
                errors[CONF_PASSWORD] = "invalid_password"
            else:
                return self._save({**self.config_entry.data, CONF_PASSWORD: password})
        return self.async_show_form(
            step_id="change_password",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): PASSWORD_SELECTOR}),
            errors=errors,
            description_placeholders={"name": self.config_entry.title},
        )

    async def async_step_remove_password(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Remove the saved password after a warning."""
        if user_input is not None:
            data = dict(self.config_entry.data)
            data.pop(CONF_PASSWORD, None)
            return self._save(data)
        return self.async_show_form(
            step_id="remove_password",
            data_schema=vol.Schema({}),
            description_placeholders={"name": self.config_entry.title},
        )

    @callback
    def _save(self, data: dict[str, Any]) -> ConfigFlowResult:
        old_data = dict(self.config_entry.data)
        if data != old_data:
            self.hass.config_entries.async_update_entry(self.config_entry, data=data)
        if (CONF_PASSWORD in data) != (CONF_PASSWORD in old_data):
            # The Find it button exists only while a password is saved.
            self.hass.config_entries.async_schedule_reload(self.config_entry.entry_id)
        return self.async_create_entry(data={})


async def _await_shielded(task: asyncio.Task[bool | str]) -> bool | str:
    """Wait for a task without letting a cancel reach it."""
    return await asyncio.shield(task)
