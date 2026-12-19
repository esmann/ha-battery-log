"""Repairs fix flows: move battery history to a re-paired / replaced device."""

from __future__ import annotations

from typing import Any

import probatio as vol

from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.selector import SelectOptionDict, SelectSelector, SelectSelectorConfig

from .const import DOMAIN
from .manager import BatteryLogManager

_NONE = "__none__"


def _manager(hass: HomeAssistant) -> BatteryLogManager | None:
    for entry in hass.config_entries.async_entries(DOMAIN):
        if (m := getattr(entry, "runtime_data", None)) is not None:
            return m
    return None


class MigrateHistoryFlow(RepairsFlow):
    def __init__(self, data: dict[str, Any]) -> None:
        self._from_id: str | None = data.get("from_id")
        self._to_id: str = data["to_id"]

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        # HA passes the issue data in here; just route to the real form.
        if self._from_id is not None:
            return await self.async_step_confirm()
        return await self.async_step_pick()

    async def async_step_confirm(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """IEEE match: move or ignore."""
        manager = _manager(self.hass)
        if manager is None or self._from_id is None:
            return self.async_abort(reason="not_loaded")
        if user_input is not None:
            if user_input["action"] == "move":
                manager.migrate(self._from_id, self._to_id)
            else:
                manager.dismiss_migration(self._to_id)
            return self.async_create_entry(data={})
        return self.async_show_form(
            step_id="confirm",
            data_schema=vol.Schema(
                {
                    vol.Required("action", default="move"): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(value="move", label="Move the history"),
                                SelectOptionDict(value="ignore", label="Ignore, start fresh"),
                            ]
                        )
                    )
                }
            ),
        )

    async def async_step_pick(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """No IEEE match: let the user pick an orphan (or say it's new)."""
        manager = _manager(self.hass)
        if manager is None:
            return self.async_abort(reason="not_loaded")
        orphans = manager.orphans()
        if user_input is not None:
            choice = user_input["source"]
            if choice == _NONE:
                manager.dismiss_migration(self._to_id)
            else:
                manager.migrate(choice, self._to_id)
            return self.async_create_entry(data={})
        options = [SelectOptionDict(value=_NONE, label="None, this is a new device")] + [
            SelectOptionDict(
                value=o["device_id"],
                label=f"{o['name']} ({o['area']}, {o['replacement_count']} changes)",
            )
            for o in orphans
        ]
        return self.async_show_form(
            step_id="pick",
            data_schema=vol.Schema(
                {vol.Required("source", default=_NONE): SelectSelector(SelectSelectorConfig(options=options))}
            ),
        )


async def async_create_fix_flow(
    hass: HomeAssistant, issue_id: str, data: dict[str, Any] | None
) -> RepairsFlow:
    assert data is not None
    return MigrateHistoryFlow(dict(data))
