"""History migration: IEEE matching (ZHA -> Z2M) and the Repairs fix flows."""

from datetime import timedelta

import pytest
from pytest_homeassistant.common import async_fire_time_changed
from pytest_homeassistant.components.repairs import process_repair_fix_flow, start_repair_fix_flow

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr, issue_registry as ir

from custom_components.battery_log.const import DOMAIN
from custom_components.battery_log.manager import normalize_ieee

from .conftest import view


@pytest.mark.parametrize(
    ("pairs", "expected"),
    [
        ([("zha", "00:15:8D:00:01:A2:B3:C4")], "00158d0001a2b3c4"),
        ([("mqtt", "zigbee2mqtt_0x00158d0001a2b3c4")], "00158d0001a2b3c4"),
        ([("zigbee", "00:15:8d:00:01:a2:b3:c4")], "00158d0001a2b3c4"),
        ([("bluetooth", "AA:BB:CC:DD:EE:FF")], None),  # 6-byte MAC is not an IEEE address
        ([("matter", "deviceid_1234-0000000000000001-MatterNodeDevice")], None),
    ],
)
def test_normalize_ieee(pairs, expected) -> None:
    assert normalize_ieee(pairs) == expected


async def _settle(hass, freezer) -> None:
    """Let the 1 s rescan debouncer run."""
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def _repaired(hass, freezer, add_device, setup_integration):
    old = add_device("Kitchen door", identifiers={("zha", "00:15:8d:00:01:a2:b3:c5")})
    entry = await setup_integration()
    m = entry.runtime_data
    m.set_device_config(old.device_id, {"battery_type": "CR1632"})
    await hass.services.async_call(
        DOMAIN, "record_replacement",
        {"device_id": old.device_id, "timestamp": "2026-01-01T00:00:00+00:00"}, blocking=True,
    )
    # Re-pair: the old ZHA device disappears, a Z2M device with the same IEEE appears
    dr.async_get(hass).async_remove_device(old.device_id)
    await _settle(hass, freezer)
    new = add_device("Kitchen door", identifiers={("mqtt", "zigbee2mqtt_0x00158d0001a2b3c5")})
    await _settle(hass, freezer)
    return entry, old, new


async def test_ieee_match_offers_and_moves_history(
    hass: HomeAssistant, hass_client, freezer, add_device, setup_integration
) -> None:
    entry, old, new = await _repaired(hass, freezer, add_device, setup_integration)
    assert [o["device_id"] for o in entry.runtime_data.orphans()] == [old.device_id]

    issue_id = f"migrate_{new.device_id}"
    issue = ir.async_get(hass).async_get_issue(DOMAIN, issue_id)
    assert issue is not None and issue.translation_key == "migrate_ieee"

    client = await hass_client()
    flow = await start_repair_fix_flow(client, DOMAIN, issue_id)
    assert flow["step_id"] == "confirm"
    result = await process_repair_fix_flow(client, flow["flow_id"], {"action": "move"})
    assert result["type"] == "create_entry"

    v = view(entry, new.device_id)
    assert v["replacement_count"] == 1 and v["battery_type"] == "CR1632"
    assert entry.runtime_data.orphans() == []
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None


async def test_ignore_keeps_fresh_history(hass, hass_client, freezer, add_device, setup_integration) -> None:
    entry, _old, new = await _repaired(hass, freezer, add_device, setup_integration)
    client = await hass_client()
    flow = await start_repair_fix_flow(client, DOMAIN, f"migrate_{new.device_id}")
    await process_repair_fix_flow(client, flow["flow_id"], {"action": "ignore"})
    assert view(entry, new.device_id)["replacement_count"] == 0
    assert entry.runtime_data.store.get(new.device_id)["migration_dismissed"] is True


async def test_non_zigbee_replacement_pick_flow(hass, hass_client, freezer, add_device, setup_integration) -> None:
    old = add_device("Remote", "binary", "off", identifiers={("ble", "remote-1")})
    entry = await setup_integration()
    await hass.services.async_call(DOMAIN, "record_replacement", {"device_id": old.device_id}, blocking=True)
    dr.async_get(hass).async_remove_device(old.device_id)
    await _settle(hass, freezer)
    new = add_device("Remote v2", "binary", "off", identifiers={("ble", "remote-2")})
    await _settle(hass, freezer)

    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"migrate_{new.device_id}")
    assert issue is not None and issue.translation_key == "migrate_pick"
    client = await hass_client()
    flow = await start_repair_fix_flow(client, DOMAIN, f"migrate_{new.device_id}")
    assert flow["step_id"] == "pick"
    result = await process_repair_fix_flow(client, flow["flow_id"], {"source": old.device_id})
    assert result["type"] == "create_entry"
    assert view(entry, new.device_id)["replacement_count"] == 1


async def test_device_without_history_is_forgotten(hass, freezer, add_device, setup_integration) -> None:
    dev = add_device("Temp")
    entry = await setup_integration()
    dr.async_get(hass).async_remove_device(dev.device_id)
    await _settle(hass, freezer)
    assert entry.runtime_data.store.get(dev.device_id) is None
    assert entry.runtime_data.orphans() == []


async def test_migrate_to_itself_is_rejected(hass, add_device, setup_integration) -> None:
    dev = add_device("Door")
    entry = await setup_integration()
    await hass.services.async_call(DOMAIN, "record_replacement", {"device_id": dev.device_id}, blocking=True)
    for mode in ("merge", "replace"):
        with pytest.raises(ServiceValidationError):
            await hass.services.async_call(
                DOMAIN, "migrate_history",
                {"from_device_id": dev.device_id, "to_device_id": dev.device_id, "mode": mode},
                blocking=True,
            )
    with pytest.raises(ValueError):
        entry.runtime_data.store.migrate(dev.device_id, dev.device_id, replace=True)
    assert view(entry, dev.device_id)["replacement_count"] == 1


async def _ignore(hass, device_id, ignored=True) -> None:
    await hass.services.async_call(
        DOMAIN, "set_ignored", {"device_id": device_id, "ignored": ignored}, blocking=True
    )
    await hass.async_block_till_done()


async def test_ignoring_withdraws_and_unignoring_restores_the_offer(
    hass, freezer, add_device, setup_integration
) -> None:
    _entry, _old, new = await _repaired(hass, freezer, add_device, setup_integration)
    issues = ir.async_get(hass)
    issue_id = f"migrate_{new.device_id}"
    assert issues.async_get_issue(DOMAIN, issue_id) is not None

    await _ignore(hass, new.device_id)
    assert issues.async_get_issue(DOMAIN, issue_id) is None
    await _ignore(hass, new.device_id, False)
    assert issues.async_get_issue(DOMAIN, issue_id) is not None


async def test_no_offer_for_an_ignored_successor(hass, freezer, add_device, setup_integration) -> None:
    """The successor is already there (and ignored) when the old device disappears."""
    old = add_device("Kitchen door", identifiers={("zha", "00:15:8d:00:01:a2:b3:c6")})
    await setup_integration()
    await hass.services.async_call(DOMAIN, "record_replacement", {"device_id": old.device_id}, blocking=True)
    new = add_device("Kitchen door z2m", identifiers={("mqtt", "zigbee2mqtt_0x00158d0001a2b3c6")})
    await _settle(hass, freezer)
    await _ignore(hass, new.device_id)

    dr.async_get(hass).async_remove_device(old.device_id)
    await _settle(hass, freezer)
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"migrate_{new.device_id}") is None
