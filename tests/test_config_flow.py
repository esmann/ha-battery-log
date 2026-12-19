"""Config flow, options flow, YAML import, removal cleanup."""

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr, entity_registry as er, issue_registry as ir
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import flush_store

from custom_components.battery_log.const import DEFAULT_OPTIONS, DOMAIN, STORAGE_KEY

from .conftest import SOURCE


async def test_user_flow_creates_single_entry(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"] == DEFAULT_OPTIONS
    await hass.async_block_till_done()

    again = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert again["type"] is FlowResultType.ABORT


async def test_yaml_import(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, DOMAIN, {DOMAIN: {"low_threshold": 10}})
    await hass.async_block_till_done()
    entries = hass.config_entries.async_entries(DOMAIN)
    assert len(entries) == 1 and entries[0].options["low_threshold"] == 10


async def test_options_flow(hass: HomeAssistant, setup_integration) -> None:
    entry = await setup_integration()
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"low_threshold": 15, "dead_grace_min": 30, "create_repairs": False, "use_battery_library": False},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["low_threshold"] == 15
    assert entry.runtime_data.low_threshold == 15  # reloaded with new options


async def test_remove_cleans_up_everything(
    hass: HomeAssistant, hass_storage, add_device, setup_integration
) -> None:
    dev = add_device("Door", identifiers={("zha", "00:15:8d:00:01:a2:b3:c5")})
    entry = await setup_integration()
    await hass.services.async_call(DOMAIN, "record_replacement", {"device_id": dev.device_id}, blocking=True)
    await flush_store(entry.runtime_data.store._store)
    assert STORAGE_KEY in hass_storage
    ir.async_create_issue(hass, DOMAIN, "leftover", is_fixable=False, severity=ir.IssueSeverity.WARNING,
                          translation_key="device_dead")  # e.g. from an older version, not entry-linked
    source_device_before = dr.async_get(hass).async_get(dev.device_id)

    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()

    assert STORAGE_KEY not in hass_storage
    assert not [k for k in ir.async_get(hass).issues if k[0] == DOMAIN]
    assert not [e for e in er.async_get(hass).entities.values() if e.platform == DOMAIN]
    assert not [d for d in dr.async_get(hass).devices if (DOMAIN, entry.entry_id) in d.identifiers]
    # The source device and its entity are untouched
    after = dr.async_get(hass).async_get(dev.device_id)
    assert after is not None and after.config_entry_id == source_device_before.config_entry_id
    assert er.async_get(hass).async_get(dev.entity_id).platform == SOURCE
