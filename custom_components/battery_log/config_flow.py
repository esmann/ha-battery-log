"""Config + options flow for Battery Log."""

from __future__ import annotations

from typing import Any

import probatio as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    DeviceSelector,
    DeviceSelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
)

from .const import (
    CONF_DEAD_GRACE,
    CONF_EXCLUDE_DEVICES,
    CONF_EXCLUDE_LABEL,
    CONF_LOW_THRESHOLD,
    CONF_REPAIRS,
    CONF_USE_LIBRARY,
    DEFAULT_OPTIONS,
    DOMAIN,
)

OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_LOW_THRESHOLD): NumberSelector(
            NumberSelectorConfig(min=0, max=100, step=1, unit_of_measurement="%", mode=NumberSelectorMode.BOX)
        ),
        vol.Required(CONF_DEAD_GRACE): NumberSelector(
            NumberSelectorConfig(min=0, max=10080, step=1, unit_of_measurement="min", mode=NumberSelectorMode.BOX)
        ),
        vol.Required(CONF_REPAIRS): BooleanSelector(),
        vol.Required(CONF_USE_LIBRARY): BooleanSelector(),
        vol.Optional(CONF_EXCLUDE_DEVICES): DeviceSelector(DeviceSelectorConfig(multiple=True)),
        vol.Optional(CONF_EXCLUDE_LABEL): TextSelector(),
    }
)


class BatteryLogConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if user_input is not None:
            return self.async_create_entry(title="Battery Log", data={}, options=dict(DEFAULT_OPTIONS))
        return self.async_show_form(step_id="user")

    async def async_step_import(self, import_data: dict[str, Any]) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title="Battery Log", data={}, options={**DEFAULT_OPTIONS, **import_data}
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return BatteryLogOptionsFlow()


class BatteryLogOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            user_input.setdefault(CONF_EXCLUDE_DEVICES, [])
            user_input.setdefault(CONF_EXCLUDE_LABEL, "")
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                OPTIONS_SCHEMA, {**DEFAULT_OPTIONS, **self.config_entry.options}
            ),
        )
