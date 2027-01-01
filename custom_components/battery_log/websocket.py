"""WebSocket API used by the Lovelace card."""

from __future__ import annotations

from typing import Any

import probatio as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import DOMAIN, SIGNAL_UPDATE


def _snapshot(hass: HomeAssistant) -> dict[str, Any] | None:
    for entry in hass.config_entries.async_entries(DOMAIN):
        if (m := getattr(entry, "runtime_data", None)) is not None:
            return {
                "devices": m.views(include_ignored=True),
                "orphans": m.orphans(),
                "shopping_list": m.shopping_list(),
                "options": {"low_threshold": m.low_threshold, "dead_grace_min": m.dead_grace},
                "library": m.library_info(),
                "brands": m.store.brands(),
                "last_brand_by_type": m.store.last_brand_by_type(),
            }
    return None


@callback
def async_register_websocket(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_devices)
    websocket_api.async_register_command(hass, ws_subscribe)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/devices"})
@callback
def ws_devices(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    if (snap := _snapshot(hass)) is None:
        connection.send_error(msg["id"], "not_loaded", "Battery Log is not set up")
        return
    connection.send_result(msg["id"], snap)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/subscribe"})
@callback
def ws_subscribe(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    pending: list[bool] = []

    @callback
    def _flush() -> None:
        pending.clear()
        if (snap := _snapshot(hass)) is not None:
            connection.send_message(websocket_api.event_message(msg["id"], snap))

    @callback
    def _changed() -> None:
        # coalesce bursts (e.g. rescans) into a single push per loop iteration
        if not pending:
            pending.append(True)
            hass.loop.call_soon(_flush)

    connection.subscriptions[msg["id"]] = async_dispatcher_connect(hass, SIGNAL_UPDATE, _changed)
    connection.send_result(msg["id"])
    _flush()
