"""Per-device low / dead binary sensors."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import BatteryLogDeviceEntity, setup_device_entities


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    setup_device_entities(
        hass,
        entry,
        async_add_entities,
        lambda m, d: [
            BatteryLowSensor(m, d, "battery_low", "Battery low"),
            BatteryDeadSensor(m, d, "battery_dead", "Battery dead"),
        ],
    )


class BatteryLowSensor(BatteryLogDeviceEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.BATTERY

    @property
    def is_on(self) -> bool | None:
        return bool(v["low"]) if (v := self.view) else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if (v := self.view) is None:
            return None
        return {"level": v["level"], "threshold": v["threshold"], "source_entity": v["primary_entity"]}


class BatteryDeadSensor(BatteryLogDeviceEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_icon = "mdi:battery-off-outline"

    @property
    def is_on(self) -> bool | None:
        return bool(v["dead"]) if (v := self.view) else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if (v := self.view) is None:
            return None
        return {"unavailable_since": v["unavailable_since"], "grace_minutes": v["dead_grace_min"]}
