"""Battery Log: battery levels, dead devices and battery-change history."""

from __future__ import annotations

import logging

import probatio as vol

from homeassistant.config_entries import SOURCE_IMPORT, ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv, issue_registry as ir
from homeassistant.helpers.typing import ConfigType

from .const import (
    CONF_DEAD_GRACE,
    CONF_EXCLUDE_LABEL,
    CONF_LOW_THRESHOLD,
    CONF_REPAIRS,
    CONF_USE_LIBRARY,
    DOMAIN,
)
from .frontend import async_register_frontend
from .manager import BatteryLogManager
from .services import async_register_services
from .store import BatteryLogStore
from .websocket import async_register_websocket

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.SENSOR]

type BatteryLogConfigEntry = ConfigEntry[BatteryLogManager]

# Optional YAML (`battery_log:`) just imports a config entry once.
CONFIG_SCHEMA = vol.Schema(
    {
        DOMAIN: vol.Any(
            None,
            vol.Schema(
                {
                    vol.Optional(CONF_LOW_THRESHOLD): vol.Coerce(float),
                    vol.Optional(CONF_DEAD_GRACE): vol.Coerce(float),
                    vol.Optional(CONF_REPAIRS): cv.boolean,
                    vol.Optional(CONF_EXCLUDE_LABEL): cv.string,
                    vol.Optional(CONF_USE_LIBRARY): cv.boolean,
                }
            ),
        )
    },
    extra=vol.ALLOW_EXTRA,
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    async_register_services(hass)
    async_register_websocket(hass)
    await async_register_frontend(hass)
    if DOMAIN in config and not hass.config_entries.async_entries(DOMAIN):
        hass.async_create_task(
            hass.config_entries.flow.async_init(
                DOMAIN, context={"source": SOURCE_IMPORT}, data=config[DOMAIN] or {}
            )
        )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: BatteryLogConfigEntry) -> bool:
    manager = BatteryLogManager(hass, entry, BatteryLogStore(hass))
    await manager.async_setup()
    entry.runtime_data = manager
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    manager.async_start()
    entry.async_on_unload(manager.async_stop)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: BatteryLogConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        # Saves are delayed 2 s; don't lose a change made just before a reload
        await entry.runtime_data.store.async_flush()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: BatteryLogConfigEntry) -> None:
    """Integration deleted: remove everything it stored.

    HA itself removes our entities, our "Battery Log" device and issues linked to
    this entry. We delete the battery history file and any leftover issues.
    """
    await BatteryLogStore(hass).async_remove()
    issues = ir.async_get(hass)
    for domain, issue_id in [key for key in issues.issues if key[0] == DOMAIN]:
        ir.async_delete_issue(hass, domain, issue_id)
    _LOGGER.info("Battery Log removed; battery history (.storage/battery_log) deleted")


async def _async_options_updated(hass: HomeAssistant, entry: BatteryLogConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
