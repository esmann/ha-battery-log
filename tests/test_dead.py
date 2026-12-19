"""Dead detection: grace period, Repairs entry, recovery."""

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
from pytest_homeassistant.common import async_fire_time_changed

from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from custom_components.battery_log.const import DOMAIN

from .conftest import view


async def test_dead_after_grace_and_recovery(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, add_device, setup_integration
) -> None:
    dev = add_device("Hallway motion", "percent", 50)
    entry = await setup_integration(dead_grace_min=15)
    issues = ir.async_get(hass)

    hass.states.async_set(dev.entity_id, "unavailable")
    await hass.async_block_till_done()
    assert view(entry, dev.device_id)["dead"] is False  # still within grace

    freezer.tick(timedelta(minutes=14))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert view(entry, dev.device_id)["dead"] is False

    freezer.tick(timedelta(minutes=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert view(entry, dev.device_id)["dead"] is True
    assert hass.states.get("sensor.battery_log_dead").state == "1"
    issue = issues.async_get_issue(DOMAIN, f"dead_{dev.device_id}")
    assert issue is not None and issue.config_entry_id == entry.entry_id

    hass.states.async_set(dev.entity_id, "40", {"device_class": "battery"})
    await hass.async_block_till_done()
    assert view(entry, dev.device_id)["dead"] is False
    assert issues.async_get_issue(DOMAIN, f"dead_{dev.device_id}") is None


async def test_unknown_is_not_dead(hass, freezer, add_device, setup_integration) -> None:
    dev = add_device("Sleepy", "percent", 50)
    entry = await setup_integration(dead_grace_min=1)
    hass.states.async_set(dev.entity_id, "unknown")
    freezer.tick(timedelta(hours=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert view(entry, dev.device_id)["dead"] is False


async def test_repairs_can_be_disabled(hass, freezer, add_device, setup_integration) -> None:
    dev = add_device("Door", "percent", 50)
    entry = await setup_integration(dead_grace_min=1, create_repairs=False)
    hass.states.async_set(dev.entity_id, "unavailable")
    freezer.tick(timedelta(minutes=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert view(entry, dev.device_id)["dead"] is True
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"dead_{dev.device_id}") is None
