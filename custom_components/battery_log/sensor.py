"""Last-replaced timestamp per device, plus aggregate dead/low/shopping sensors."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .entity import BatteryLogDeviceEntity, BatteryLogHubEntity, setup_device_entities
from .manager import BatteryLogManager


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    manager: BatteryLogManager = entry.runtime_data
    async_add_entities(
        [
            DeadBatteriesSensor(manager, "dead", "Dead"),
            LowBatteriesSensor(manager, "low", "Low"),
            ShoppingListSensor(manager, "shopping_list", "Shopping list"),
        ]
    )
    setup_device_entities(
        hass,
        entry,
        async_add_entities,
        lambda m, d: [LastReplacedSensor(m, d, "battery_last_replaced", "Battery last replaced")],
    )


class LastReplacedSensor(BatteryLogDeviceEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:battery-clock"

    @property
    def native_value(self) -> datetime | None:
        if (v := self.view) and v["last_replaced"]:
            return dt_util.parse_datetime(v["last_replaced"])
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if (v := self.view) is None:
            return None
        # History itself stays out of attributes (keeps the recorder lean);
        # the card reads it over the websocket API.
        return {
            "replacement_count": v["replacement_count"],
            "avg_interval_days": v["avg_interval_days"],
            "next_predicted": v["next_predicted"],
            "battery_type": v["battery_type"],
            "battery_qty": v["battery_qty"],
            "battery_type_source": v["battery_type_source"],
            "last_brand": v["last_brand"],
            "last_start_level": v["last_start_level"],
            "last_start_voltage": v["last_start_voltage"],
        }


def _brief(v: dict[str, Any]) -> dict[str, Any]:
    return {
        "device_id": v["device_id"],
        "name": v["name"],
        "area": v["area"],
        "level": v["level"],
        "display": v["display"],
        "battery_type": v["battery_type"],
        "battery_qty": v["battery_qty"],
    }


class DeadBatteriesSensor(BatteryLogHubEntity, SensorEntity):
    _attr_icon = "mdi:battery-off"
    _attr_native_unit_of_measurement = "devices"

    @property
    def native_value(self) -> int:
        return sum(1 for v in self.manager.views() if v["dead"])

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "devices": [
                {**_brief(v), "since": v["unavailable_since"]}
                for v in self.manager.views()
                if v["dead"]
            ]
        }


class LowBatteriesSensor(BatteryLogHubEntity, SensorEntity):
    _attr_icon = "mdi:battery-alert-variant-outline"
    _attr_native_unit_of_measurement = "devices"

    @property
    def native_value(self) -> int:
        return sum(1 for v in self.manager.views() if v["low"])

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        low = [v for v in self.manager.views() if v["low"]]
        low.sort(key=lambda v: (v["level"] is None, v["level"] or 0))
        return {"devices": [_brief(v) for v in low]}


class ShoppingListSensor(BatteryLogHubEntity, SensorEntity):
    _attr_icon = "mdi:cart-outline"
    _attr_native_unit_of_measurement = "batteries"

    @property
    def native_value(self) -> int:
        return sum(self.manager.shopping_list().values())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        items = self.manager.shopping_list()
        return {
            "items": items,
            "summary": ", ".join(f"{qty}× {kind}" for kind, qty in items.items()),
        }
