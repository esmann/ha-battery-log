"""Service actions."""

from __future__ import annotations

from datetime import datetime

import probatio as vol

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .const import DEVICE_CONFIG_KEYS, DOMAIN, SOURCE_MANUAL
from .manager import BatteryLogManager


def _get_manager(hass: HomeAssistant) -> BatteryLogManager:
    for entry in hass.config_entries.async_entries(DOMAIN):
        if getattr(entry, "runtime_data", None) is not None:
            return entry.runtime_data
    raise ServiceValidationError("Battery Log is not set up")


def _parse_ts(value: datetime | str | None) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, str):
        value = value.strip()
        if (d := dt_util.parse_date(value)) is not None and len(value) == 10:
            parsed = datetime(d.year, d.month, d.day, 12, 0)  # date only: noon local
        elif (parsed := dt_util.parse_datetime(value)) is None:
            raise vol.Invalid(f"Invalid date/time: {value}")
        value = parsed
    if value.tzinfo is None:  # naive = local time
        value = value.replace(tzinfo=dt_util.get_default_time_zone())
    return dt_util.as_utc(value)


def _nullable(validator):
    return vol.Any(None, validator)


RECORD_SCHEMA = vol.Schema(
    {
        vol.Required("device_id"): cv.string,
        vol.Optional("timestamp"): vol.Any(None, cv.string, cv.datetime),
        vol.Optional("note"): vol.Any(None, cv.string),
        vol.Optional("brand"): vol.Any(None, cv.string),
        vol.Optional("start_level"): _nullable(vol.All(vol.Coerce(float), vol.Range(0, 100))),
        vol.Optional("start_voltage"): _nullable(vol.All(vol.Coerce(float), vol.Range(0, 100))),
    }
)
UPDATE_SCHEMA = vol.Schema(
    {
        vol.Required("device_id"): cv.string,
        vol.Required("replacement_id"): cv.string,
        vol.Optional("timestamp"): vol.Any(cv.string, cv.datetime),
        vol.Optional("note"): vol.Any(None, cv.string),
        vol.Optional("brand"): vol.Any(None, cv.string),
        vol.Optional("battery_type"): vol.Any(None, cv.string),
        vol.Optional("start_level"): _nullable(vol.All(vol.Coerce(float), vol.Range(0, 100))),
        vol.Optional("start_voltage"): _nullable(vol.All(vol.Coerce(float), vol.Range(0, 100))),
    }
)
DELETE_SCHEMA = vol.Schema(
    {vol.Required("device_id"): cv.string, vol.Required("replacement_id"): cv.string}
)
UNDO_SCHEMA = vol.Schema({vol.Required("device_id"): cv.string})
CONFIG_SCHEMA = vol.Schema(
    {
        vol.Required("device_id"): cv.string,
        vol.Optional("low_threshold"): _nullable(vol.All(vol.Coerce(float), vol.Range(0, 100))),
        vol.Optional("dead_grace_min"): _nullable(vol.All(vol.Coerce(float), vol.Range(0))),
        vol.Optional("battery_type"): _nullable(cv.string),
        vol.Optional("battery_qty"): _nullable(vol.All(vol.Coerce(int), vol.Range(1, 99))),
        vol.Optional("voltage_min"): _nullable(vol.Coerce(float)),
        vol.Optional("voltage_max"): _nullable(vol.Coerce(float)),
        vol.Optional("primary_entity"): _nullable(cv.entity_id),
    }
)
IGNORE_SCHEMA = vol.Schema(
    {vol.Required("device_id"): cv.string, vol.Optional("ignored", default=True): cv.boolean}
)
MIGRATE_SCHEMA = vol.Schema(
    {
        vol.Required("from_device_id"): cv.string,
        vol.Required("to_device_id"): cv.string,
        vol.Optional("mode", default="merge"): vol.In(["merge", "replace"]),
    }
)


@callback
def async_register_services(hass: HomeAssistant) -> None:
    def _wrap(fn):
        @callback
        def handler(call: ServiceCall):
            try:
                return fn(_get_manager(hass), call)
            except KeyError as err:
                raise ServiceValidationError(f"Unknown or untracked device: {err}") from err
        return handler

    def record(m: BatteryLogManager, call: ServiceCall):
        try:
            ts = _parse_ts(call.data.get("timestamp"))
        except vol.Invalid as err:
            raise ServiceValidationError(str(err)) from err
        entry = m.record_replacement(
            call.data["device_id"],
            ts,
            SOURCE_MANUAL,
            note=call.data.get("note"),
            brand=call.data.get("brand"),
            start_level=call.data.get("start_level"),
            start_voltage=call.data.get("start_voltage"),
        )
        return {"replacement": entry} if call.return_response else None

    def update(m: BatteryLogManager, call: ServiceCall):
        values = {
            k: v
            for k, v in call.data.items()
            if k in ("note", "brand", "battery_type", "start_level", "start_voltage")
        }
        if "timestamp" in call.data:
            try:
                values["timestamp"] = _parse_ts(call.data["timestamp"])
            except vol.Invalid as err:
                raise ServiceValidationError(str(err)) from err
        entry = m.update_replacement(call.data["device_id"], call.data["replacement_id"], values)
        if entry is None:
            raise ServiceValidationError("Replacement entry not found")
        return {"replacement": entry} if call.return_response else None

    def delete(m: BatteryLogManager, call: ServiceCall):
        if not m.delete_replacement(call.data["device_id"], call.data["replacement_id"]):
            raise ServiceValidationError("Replacement entry not found")

    def undo(m: BatteryLogManager, call: ServiceCall):
        if m.undo_last(call.data["device_id"]) is None:
            raise ServiceValidationError("Nothing to undo")

    def set_config(m: BatteryLogManager, call: ServiceCall):
        values = {k: v for k, v in call.data.items() if k in DEVICE_CONFIG_KEYS}
        if values.get("battery_type") == "":
            values["battery_type"] = None
        m.set_device_config(call.data["device_id"], values)

    def set_ignored(m: BatteryLogManager, call: ServiceCall):
        m.set_ignored(call.data["device_id"], call.data["ignored"])

    def migrate(m: BatteryLogManager, call: ServiceCall):
        if call.data["from_device_id"] == call.data["to_device_id"]:
            raise ServiceValidationError("The source and target device must be different")
        moved = m.migrate(
            call.data["from_device_id"], call.data["to_device_id"], call.data["mode"] == "replace"
        )
        return {"moved": moved} if call.return_response else None

    hass.services.async_register(
        DOMAIN, "record_replacement", _wrap(record), RECORD_SCHEMA, SupportsResponse.OPTIONAL
    )
    hass.services.async_register(
        DOMAIN, "update_replacement", _wrap(update), UPDATE_SCHEMA, SupportsResponse.OPTIONAL
    )
    hass.services.async_register(DOMAIN, "delete_replacement", _wrap(delete), DELETE_SCHEMA)
    hass.services.async_register(DOMAIN, "undo_last", _wrap(undo), UNDO_SCHEMA)
    hass.services.async_register(DOMAIN, "set_device_config", _wrap(set_config), CONFIG_SCHEMA)
    hass.services.async_register(DOMAIN, "set_ignored", _wrap(set_ignored), IGNORE_SCHEMA)
    hass.services.async_register(
        DOMAIN, "migrate_history", _wrap(migrate), MIGRATE_SCHEMA, SupportsResponse.OPTIONAL
    )
