"""'Battery replaced' button per device."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import SOURCE_BUTTON
from .entity import BatteryLogDeviceEntity, setup_device_entities


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    setup_device_entities(
        hass,
        entry,
        async_add_entities,
        lambda m, d: [BatteryReplacedButton(m, d, "battery_replaced", "Battery replaced")],
    )


class BatteryReplacedButton(BatteryLogDeviceEntity, ButtonEntity):
    _attr_icon = "mdi:battery-sync"

    async def async_press(self) -> None:
        self.manager.record_replacement(self._device_id, None, SOURCE_BUTTON)
