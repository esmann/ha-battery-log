"""Discovery, evaluation, entities and the library suggestion."""

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from custom_components.battery_log.const import DOMAIN

from .conftest import SOURCE, view


def _entity_id(hass, domain, device_id, key):
    return er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"{device_id}_{key}")


async def test_discovery_and_kinds(hass: HomeAssistant, add_device, setup_integration) -> None:
    pct = add_device("Hallway motion", "percent", 80, area="Hallway")
    volt = add_device("Garden thermometer", "voltage", 2.9)
    binary = add_device("Remote", "binary", "off")
    mains = add_device("Plug", "mains", 12)
    entry = await setup_integration()
    m = entry.runtime_data

    assert set(m.devices) == {pct.device_id, volt.device_id, binary.device_id}
    assert mains.device_id not in m.devices

    v = view(entry, pct.device_id)
    assert (v["kind"], v["level"], v["area"], v["low"]) == ("percent", 80.0, "Hallway", False)
    v = view(entry, volt.device_id)
    assert (v["kind"], v["voltage"], v["level"], v["display"]) == ("voltage", 2.9, None, "2.90 V")
    assert view(entry, binary.device_id)["display"] == "OK"


async def test_low_threshold_and_voltage_range(hass, add_device, setup_integration) -> None:
    pct = add_device("Door", "percent", 5)
    volt = add_device("Thermo", "voltage", 2.5)
    binary = add_device("Remote", "binary", "on")
    entry = await setup_integration(low_threshold=5)
    m = entry.runtime_data

    assert view(entry, pct.device_id)["low"] is True  # <= threshold
    assert view(entry, binary.device_id)["low"] is True

    m.set_device_config(volt.device_id, {"voltage_min": 2.4, "voltage_max": 3.0, "low_threshold": 20})
    v = view(entry, volt.device_id)
    assert round(v["level"]) == 17 and v["low"] is True

    hass.states.async_set(pct.entity_id, "50", {"device_class": "battery"})
    await hass.async_block_till_done()
    assert view(entry, pct.device_id)["low"] is False
    assert hass.states.get(_entity_id(hass, "binary_sensor", pct.device_id, "battery_low")).state == "off"


async def test_entities_attach_without_touching_source_device(hass, add_device, setup_integration) -> None:
    dev = add_device("Hallway motion")
    entry = await setup_integration()
    ent_reg = er.async_get(hass)

    for domain, key in [
        ("button", "battery_replaced"),
        ("sensor", "battery_last_replaced"),
        ("binary_sensor", "battery_low"),
        ("binary_sensor", "battery_dead"),
    ]:
        entity_id = _entity_id(hass, domain, dev.device_id, key)
        assert entity_id, key
        reg = ent_reg.async_get(entity_id)
        assert reg.device_id == dev.device_id
        assert reg.config_entry_id == entry.entry_id

    # The source device still belongs only to its own integration
    device = dr.async_get(hass).async_get(dev.device_id)
    assert hass.config_entries.async_get_entry(device.config_entry_id).domain == SOURCE

    # Aggregates live on Battery Log's own service device
    assert hass.states.get("sensor.battery_log_dead").state == "0"
    assert hass.states.get("sensor.battery_log_low").state == "0"


async def test_library_suggestion_and_manual_override(hass, add_device, setup_integration) -> None:
    dev = add_device("Remote", "binary", "on", manufacturer="IKEA of Sweden", model="Remote Control N2")
    entry = await setup_integration()
    m = entry.runtime_data

    v = view(entry, dev.device_id)
    assert (v["battery_type"], v["battery_qty"], v["battery_type_source"]) == ("AAA", 2, "library")
    assert m.shopping_list() == {"AAA": 2}  # it's low

    m.set_device_config(dev.device_id, {"battery_type": "CR2032"})
    v = view(entry, dev.device_id)
    assert (v["battery_type"], v["battery_type_source"]) == ("CR2032", "manual")

    m.set_device_config(dev.device_id, {"battery_type": None})
    assert view(entry, dev.device_id)["battery_type_source"] == "library"


async def test_library_can_be_disabled(hass, add_device, setup_integration) -> None:
    dev = add_device("Remote", "binary", "off", manufacturer="IKEA of Sweden", model="Remote Control N2")
    entry = await setup_integration(use_battery_library=False)
    assert view(entry, dev.device_id)["battery_type"] is None
    assert entry.runtime_data.library_info() is None


async def test_exclusion_removes_entities(hass, add_device, setup_integration) -> None:
    keep = add_device("Keep")
    drop = add_device("Drop")
    entry = await setup_integration()
    assert _entity_id(hass, "button", drop.device_id, "battery_replaced")

    hass.config_entries.async_update_entry(entry, options={**entry.options, "exclude_devices": [drop.device_id]})
    await hass.async_block_till_done()

    assert drop.device_id not in entry.runtime_data.devices
    assert keep.device_id in entry.runtime_data.devices
    assert _entity_id(hass, "button", drop.device_id, "battery_replaced") is None
