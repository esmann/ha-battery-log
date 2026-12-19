"""Shared fixtures: a fake "source" integration that owns battery devices."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.battery_log.const import DEFAULT_OPTIONS, DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er

SOURCE = "test_source"


@dataclass
class SourceDevice:
    device_id: str
    entity_id: str


@pytest.fixture
def source_entry(hass: HomeAssistant) -> MockConfigEntry:
    """Config entry of the (fake) integration that owns the battery devices."""
    entry = MockConfigEntry(domain=SOURCE, title="Source")
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
def add_device(hass: HomeAssistant, source_entry: MockConfigEntry):
    """Create a device with one battery entity (percent | voltage | binary | mains)."""

    def _add(
        name: str,
        kind: str = "percent",
        state: Any = 80,
        *,
        identifiers: set[tuple[str, str]] | None = None,
        manufacturer: str = "Acme",
        model: str = "Sensor",
        area: str | None = None,
    ) -> SourceDevice:
        dev_reg, ent_reg = dr.async_get(hass), er.async_get(hass)
        slug = name.lower().replace(" ", "_")
        device = dev_reg.async_get_or_create(
            config_entry_id=source_entry.entry_id,
            identifiers=identifiers or {(SOURCE, slug)},
            name=name,
            manufacturer=manufacturer,
            model=model,
        )
        if area:
            area_id = ar.async_get(hass).async_get_or_create(area).id
            dev_reg.async_update_device(device.id, area_id=area_id)
        domain, device_class, unit, suffix = {
            "percent": ("sensor", "battery", "%", "battery"),
            "voltage": ("sensor", "voltage", "V", "battery_voltage"),
            "binary": ("binary_sensor", "battery", None, "battery"),
            "mains": ("sensor", "power", "W", "power"),
        }[kind]
        ent = ent_reg.async_get_or_create(
            domain,
            SOURCE,
            f"{slug}_{suffix}",
            config_entry=source_entry,
            device_id=device.id,
            original_device_class=device_class,
            original_name="Battery voltage" if kind == "voltage" else None,
            suggested_object_id=f"{slug}_{suffix}",
        )
        attrs = {"device_class": device_class}
        if unit:
            attrs["unit_of_measurement"] = unit
        hass.states.async_set(ent.entity_id, str(state), attrs)
        return SourceDevice(device.id, ent.entity_id)

    return _add


@pytest.fixture
def setup_integration(hass: HomeAssistant):
    """Set up Battery Log with the given option overrides."""

    async def _setup(**options: Any) -> MockConfigEntry:
        entry = MockConfigEntry(
            domain=DOMAIN, title="Battery Log", options={**DEFAULT_OPTIONS, **options}
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        return entry

    return _setup


def manager(entry: MockConfigEntry):
    return entry.runtime_data


def view(entry: MockConfigEntry, device_id: str) -> dict[str, Any]:
    v = entry.runtime_data.view(device_id)
    assert v is not None
    return v
