"""Shared entity base classes."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SIGNAL_NEW_DEVICE, SIGNAL_REMOVED_DEVICE, SIGNAL_UPDATE, VERSION, signal_device
from .manager import BatteryLogManager


class BatteryLogDeviceEntity(Entity):
    """Entity attached to an existing (foreign) battery device."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, manager: BatteryLogManager, device_id: str, key: str, name: str) -> None:
        self.manager = manager
        self._device_id = device_id
        self._attr_unique_id = f"{device_id}_{key}"
        self._attr_name = name
        # Show the entity on the existing (foreign) device without adding our
        # config entry to it — same pattern as core helpers (derivative etc.).
        self.device_entry = dr.async_get(manager.hass).async_get(device_id)

    @property
    def view(self) -> dict[str, Any] | None:
        return self.manager.view(self._device_id)

    @property
    def available(self) -> bool:
        return self._device_id in self.manager.devices

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, signal_device(self._device_id), self._handle_update
            )
        )

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()


class BatteryLogHubEntity(Entity):
    """Aggregate entity living on the integration's own service device."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, manager: BatteryLogManager, key: str, name: str) -> None:
        self.manager = manager
        self._attr_unique_id = f"{manager.entry.entry_id}_{key}"
        self._attr_name = name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, manager.entry.entry_id)},
            name="Battery Log",
            manufacturer="Battery Log",
            entry_type=DeviceEntryType.SERVICE,
            sw_version=VERSION,
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_UPDATE, self._handle_update)
        )

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()


def setup_device_entities(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
    factory: Callable[[BatteryLogManager, str], list[Entity]],
) -> None:
    """Add per-device entities now and whenever a new battery device shows up."""
    manager: BatteryLogManager = entry.runtime_data
    added: set[str] = set()

    @callback
    def _add(device_id: str) -> None:
        if device_id in added or device_id not in manager.devices:
            return
        added.add(device_id)
        async_add_entities(factory(manager, device_id))

    @callback
    def _removed(device_id: str) -> None:
        added.discard(device_id)

    for device_id in list(manager.devices):
        _add(device_id)
    entry.async_on_unload(async_dispatcher_connect(hass, SIGNAL_NEW_DEVICE, _add))
    entry.async_on_unload(async_dispatcher_connect(hass, SIGNAL_REMOVED_DEVICE, _removed))
