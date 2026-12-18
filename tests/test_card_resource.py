"""When the card's dashboard resource is added and removed.

Only a tag that is actually added writes to Settings > Dashboards > Resources.
A tag shown in Discovered, the Add integration dialog, an aborted or cancelled
setup, and Ignore all leave the resources as they were. Removing the last
real tag removes the card's entry and nothing else.

Runs on the stand-ins in ha_stubs.py, with a storage resource collection that
records every write.
"""

from __future__ import annotations

from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import ha_stubs

ha_stubs.install()

from common import ADV_ADDRESS, APPLE, CHIP, COMMISSIONED, IBEACON, OTHER_TAG, SBD, TAG_MAC  # noqa: E402
from homeassistant.components import bluetooth  # noqa: E402

import custom_components.dewalt_toolconnect as integration  # noqa: E402
from custom_components.dewalt_toolconnect import config_flow, frontend  # noqa: E402
from custom_components.dewalt_toolconnect.config_flow import (  # noqa: E402
    DewaltToolConnectConfigFlow,
)

OTHER_RESOURCE = {"id": "theirs", "type": "module", "url": "/hacsfiles/other-card.js"}


class FakeResources:
    """A storage resource collection that records every write."""

    def __init__(self, items: list[dict]) -> None:
        self._stored = [dict(i) for i in items]
        self.loaded = False
        self.calls: list[tuple] = []

    async def async_get_info(self) -> dict:
        self.loaded = True
        return {"resources": len(self._stored)}

    def async_items(self) -> list[dict]:
        return list(self._stored) if self.loaded else []

    async def async_create_item(self, data: dict) -> dict:
        assert self.loaded
        item = {"id": f"id{len(self.calls)}", "type": data["res_type"], "url": data["url"]}
        self._stored.append(item)
        self.calls.append(("create", data["url"]))
        return item

    async def async_update_item(self, item_id: str, data: dict) -> dict:
        for item in self._stored:
            if item["id"] == item_id:
                item["url"] = data["url"]
        self.calls.append(("update", item_id, data["url"]))
        return {}

    async def async_delete_item(self, item_id: str) -> None:
        self._stored = [i for i in self._stored if i["id"] != item_id]
        self.calls.append(("delete", item_id))

    def card_items(self) -> list[dict]:
        return [i for i in self._stored if i["url"].startswith(frontend.CARD_URL)]


def _info(mfr: dict, address: str = ADV_ADDRESS) -> bluetooth.BluetoothServiceInfoBleak:
    return bluetooth.BluetoothServiceInfoBleak(address=address, manufacturer_data=mfr)


def _entry(entry_id: str, unique_id: str, source: str = "user") -> ha_stubs.ConfigEntry:
    return ha_stubs.ConfigEntry(
        data={"address": ADV_ADDRESS, "pti": "FE0201"},
        unique_id=unique_id,
        entry_id=entry_id,
        source=source,
    )


async def _run(coro):
    try:
        return await coro
    except ha_stubs.AbortFlow as err:
        return {"type": "abort", "reason": err.reason}


class CardResourceCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.hass = ha_stubs.FakeHass()
        self.resources = FakeResources([OTHER_RESOURCE])
        self.hass.data["lovelace"] = SimpleNamespace(
            resource_mode="storage", resources=self.resources, dashboards={}
        )

    def _flow(self, source: str) -> DewaltToolConnectConfigFlow:
        flow = DewaltToolConnectConfigFlow()
        flow.hass = self.hass
        flow.context["source"] = source
        return flow

    def assert_untouched(self) -> None:
        self.assertEqual(self.resources.calls, [])
        self.assertEqual(self.resources._stored, [OTHER_RESOURCE])
        self.assertNotIn("frontend_extra_module_url", self.hass.data)
        self.assertEqual(self.hass.static_paths, [])


class TestNothingBeforeATagIsAdded(CardResourceCase):
    async def test_discovery_never_touches_the_resources(self) -> None:
        # Not a DEWALT tag.
        result = await _run(self._flow("bluetooth").async_step_bluetooth(_info({APPLE: IBEACON})))
        self.assertEqual(result["reason"], "not_supported")
        # A tag that is set up already.
        self.hass.config_entries.entries = [_entry("e1", TAG_MAC)]
        result = await _run(self._flow("bluetooth").async_step_bluetooth(_info({SBD: COMMISSIONED})))
        self.assertEqual(result["reason"], "already_configured")
        self.hass.config_entries.entries = []
        # A new tag shown in Discovered, then left or closed.
        result = await _run(self._flow("bluetooth").async_step_bluetooth(_info({SBD: COMMISSIONED})))
        self.assertEqual((result["type"], result["step_id"]), ("menu", "setup"))
        result = await _run(self._flow("bluetooth").async_step_bluetooth(_info({SBD: CHIP})))
        self.assertEqual((result["type"], result["step_id"]), ("form", "confirm"))
        self.assert_untouched()

    async def test_the_add_dialog_never_touches_the_resources(self) -> None:
        with patch.object(bluetooth, "async_scanner_count", return_value=0):
            result = await _run(self._flow("user").async_step_user())
        self.assertEqual(result["reason"], "no_bluetooth")
        heard = [_info({SBD: COMMISSIONED}, "AA:AA:AA:AA:AA:01"), _info({SBD: OTHER_TAG}, "AA:AA:AA:AA:AA:02")]
        with patch.object(bluetooth, "async_discovered_service_info", return_value=heard):
            flow = self._flow("user")
            result = await _run(flow.async_step_user())
            self.assertEqual((result["type"], result["step_id"]), ("form", "user"))
            result = await _run(flow.async_step_user({"address": TAG_MAC}))
        self.assertEqual((result["type"], result["step_id"]), ("menu", "setup"))
        self.assert_untouched()

    async def test_the_card_question_never_touches_the_resources(self) -> None:
        flow = self._flow("bluetooth")
        await _run(flow.async_step_bluetooth(_info({SBD: CHIP})))
        choices = AsyncMock(return_value=[("lovelace", "Home")])
        with patch.object(config_flow, "async_dashboard_choices", choices):
            result = await _run(flow.async_step_confirm({}))
            self.assertEqual((result["type"], result["step_id"]), ("form", "add_card"))
            result = await _run(flow.async_step_add_card({"dashboard": "lovelace"}))
        # The flow ends here; Home Assistant then sets the entry up.
        self.assertEqual(result["type"], "create_entry")
        self.assert_untouched()

    async def test_ignore_adds_no_resource(self) -> None:
        # Ignore on the Discovered card makes an ignored entry. Home Assistant
        # sets the integration up for it (async_setup, never async_setup_entry)
        # and never calls async_remove_entry for it.
        self.hass.config_entries.entries = [_entry("ignored", TAG_MAC, source="ignore")]
        setup = getattr(integration, "async_setup", None)
        if setup is not None:
            self.assertTrue(await setup(self.hass, {}))
        self.assert_untouched()


class TestTheResourceFollowsRealTags(CardResourceCase):
    async def test_a_real_tag_adds_the_resource_once(self) -> None:
        first, second = _entry("e1", TAG_MAC), _entry("e2", "66:55:44:33:22:11")
        self.hass.config_entries.entries = [first, second]
        await integration.async_setup_entry(self.hass, first)
        await integration.async_setup_entry(self.hass, second)
        await integration.async_unload_entry(self.hass, first)
        await integration.async_setup_entry(self.hass, first)  # a reload
        self.assertEqual(len(self.resources.card_items()), 1)
        card = self.resources.card_items()[0]
        self.assertRegex(card["url"], r"\?v=\d+\.\d+\.\d+-[0-9a-f]{8}$")
        self.assertEqual(self.resources.calls, [("create", card["url"])])
        self.assertIn(OTHER_RESOURCE, self.resources._stored)
        self.assertNotIn("frontend_extra_module_url", self.hass.data)

    async def test_removing_the_last_tag_removes_the_resource(self) -> None:
        first, second = _entry("e1", TAG_MAC), _entry("e2", "66:55:44:33:22:11")
        self.hass.config_entries.entries = [first, second]
        await integration.async_setup_entry(self.hass, first)
        await integration.async_setup_entry(self.hass, second)
        await integration.async_remove_entry(self.hass, first)
        self.hass.config_entries.entries = [second]
        self.assertEqual(len(self.resources.card_items()), 1)
        await integration.async_remove_entry(self.hass, second)
        self.hass.config_entries.entries = []
        self.assertEqual(self.resources._stored, [OTHER_RESOURCE])
        # A tag added again in the same run brings it back.
        third = _entry("e3", TAG_MAC)
        self.hass.config_entries.entries = [third]
        await integration.async_setup_entry(self.hass, third)
        self.assertEqual(len(self.resources.card_items()), 1)

    async def test_an_ignored_tag_does_not_keep_the_resource(self) -> None:
        real = _entry("real", TAG_MAC)
        ignored = _entry("ignored", "66:55:44:33:22:11", source="ignore")
        self.hass.config_entries.entries = [real, ignored]
        await integration.async_setup_entry(self.hass, real)
        self.assertEqual(len(self.resources.card_items()), 1)
        await integration.async_remove_entry(self.hass, real)
        self.assertEqual(self.resources._stored, [OTHER_RESOURCE])


if __name__ == "__main__":
    unittest.main()
