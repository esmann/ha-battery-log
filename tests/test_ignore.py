"""Ignoring a device: still tracked, but left out of totals, shopping list and Repairs."""

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import async_fire_time_changed

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import issue_registry as ir

from custom_components.battery_log.const import DOMAIN

from .conftest import view


async def _ignore(hass: HomeAssistant, device_id: str, ignored: bool = True) -> None:
    await hass.services.async_call(
        DOMAIN, "set_ignored", {"device_id": device_id, "ignored": ignored}, blocking=True
    )
    await hass.async_block_till_done()


async def test_ignore_and_unignore(hass: HomeAssistant, add_device, setup_integration) -> None:
    low = add_device("Door", "percent", 3)
    ok = add_device("Window", "percent", 90)
    entry = await setup_integration()
    await hass.services.async_call(
        DOMAIN, "set_device_config",
        {"device_id": low.device_id, "battery_type": "CR2032"}, blocking=True,
    )
    await hass.async_block_till_done()
    assert hass.states.get("sensor.battery_log_low").state == "1"
    assert hass.states.get("sensor.battery_log_shopping_list").state == "1"

    await _ignore(hass, low.device_id)
    v = view(entry, low.device_id)
    assert v["ignored"] is True
    assert v["low"] is True  # the device's own state is unchanged
    assert hass.states.get("sensor.battery_log_low").state == "0"
    assert hass.states.get("sensor.battery_log_shopping_list").state == "0"
    assert [x["device_id"] for x in entry.runtime_data.views()] == [ok.device_id]
    assert len(entry.runtime_data.views(include_ignored=True)) == 2

    await _ignore(hass, low.device_id, False)
    assert view(entry, low.device_id)["ignored"] is False
    assert hass.states.get("sensor.battery_log_low").state == "1"


async def test_ignored_dead_device_has_no_repair(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, add_device, setup_integration
) -> None:
    dev = add_device("Hallway", "percent", 50)
    entry = await setup_integration(dead_grace_min=1)
    issues = ir.async_get(hass)
    hass.states.async_set(dev.entity_id, "unavailable")
    freezer.tick(timedelta(minutes=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert issues.async_get_issue(DOMAIN, f"dead_{dev.device_id}") is not None

    await _ignore(hass, dev.device_id)
    assert view(entry, dev.device_id)["dead"] is True
    assert issues.async_get_issue(DOMAIN, f"dead_{dev.device_id}") is None
    assert hass.states.get("sensor.battery_log_dead").state == "0"

    await _ignore(hass, dev.device_id, False)
    assert issues.async_get_issue(DOMAIN, f"dead_{dev.device_id}") is not None


async def test_ignored_survives_reload_and_shows_in_websocket(
    hass: HomeAssistant, hass_ws_client, add_device, setup_integration
) -> None:
    dev = add_device("Door")
    entry = await setup_integration()
    await _ignore(hass, dev.device_id)

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert view(entry, dev.device_id)["ignored"] is True

    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/devices"})
    result = (await client.receive_json())["result"]
    assert [(d["device_id"], d["ignored"]) for d in result["devices"]] == [(dev.device_id, True)]


async def test_ignore_unknown_device(hass: HomeAssistant, setup_integration) -> None:
    await setup_integration()
    with pytest.raises(ServiceValidationError):
        await _ignore(hass, "nope")
