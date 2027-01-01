"""Persistent battery-change history (.storage/battery_log)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
import uuid

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DEVICE_CONFIG_KEYS, SOURCE_MIGRATED, STORAGE_KEY, STORAGE_VERSION


# Fields of one replacement entry. Older entries get None on load.
#   brand / battery_type / battery_qty: what went in (type and qty are copied from
#     the device at the time, so later setting changes don't rewrite history)
#   start_level: battery % right after the change; start_voltage: volts (voltage sensors)
#   start_level_source: "auto" (read from the sensor) | "manual"
#   start_level_pending_until: while set and in the future, new sensor readings
#     may still raise start_level (see BatteryLogManager._capture_start)
REPLACEMENT_DEFAULTS: dict[str, Any] = {
    "note": None,
    "brand": None,
    "battery_type": None,
    "battery_qty": None,
    "start_level": None,
    "start_voltage": None,
    "start_level_source": None,
    "start_level_pending_until": None,
}


def _empty_record() -> dict[str, Any]:
    return {
        "name_snapshot": None,
        "area_snapshot": None,
        "identifiers_snapshot": [],
        "ieee": None,
        "orphaned_at": None,
        "migration_dismissed": False,
        "ignored": False,  # still tracked, but left out of lists, totals and Repairs
        "config": {key: None for key in DEVICE_CONFIG_KEYS},
        "replacements": [],
    }


class BatteryLogStore:
    """Owns the JSON document. All mutations go through here."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self.data: dict[str, Any] = {"devices": {}}

    async def async_load(self) -> None:
        if (data := await self._store.async_load()) is not None:
            self.data = data
        self.data.setdefault("devices", {})
        for rec in self.data["devices"].values():
            base = _empty_record()
            for key, value in base.items():
                rec.setdefault(key, value)
            for key in DEVICE_CONFIG_KEYS:
                rec["config"].setdefault(key, None)
            for rep in rec["replacements"]:
                for key, value in REPLACEMENT_DEFAULTS.items():
                    rep.setdefault(key, value)

    async def async_flush(self) -> None:
        """Write now instead of waiting for the delayed save (used on unload)."""
        await self._store.async_save(self.data)

    async def async_remove(self) -> None:
        """Delete .storage/battery_log (used when the integration is removed)."""
        await self._store.async_remove()

    def save(self) -> None:
        self._store.async_delay_save(lambda: self.data, 2)

    # ----- records -------------------------------------------------------

    @property
    def devices(self) -> dict[str, dict[str, Any]]:
        return self.data["devices"]

    def get(self, device_id: str) -> dict[str, Any] | None:
        return self.devices.get(device_id)

    def ensure(self, device_id: str) -> tuple[dict[str, Any], bool]:
        """Return (record, created)."""
        if device_id in self.devices:
            return self.devices[device_id], False
        rec = _empty_record()
        self.devices[device_id] = rec
        self.save()
        return rec, True

    def remove(self, device_id: str) -> None:
        if self.devices.pop(device_id, None) is not None:
            self.save()

    # ----- replacements --------------------------------------------------

    def add_replacement(
        self, device_id: str, ts: datetime, source: str, **fields: Any
    ) -> dict[str, Any]:
        rec, _ = self.ensure(device_id)
        entry = {
            "id": uuid.uuid4().hex,
            "ts": dt_util.as_utc(ts).isoformat(),
            "source": source,
            **REPLACEMENT_DEFAULTS,
        }
        entry.update((k, v) for k, v in fields.items() if k in REPLACEMENT_DEFAULTS)
        rec["replacements"].append(entry)
        rec["replacements"].sort(key=lambda r: r["ts"])
        self.save()
        return entry

    def get_replacement(self, device_id: str, replacement_id: str) -> dict[str, Any] | None:
        rec = self.get(device_id)
        if rec is None:
            return None
        return next((r for r in rec["replacements"] if r["id"] == replacement_id), None)

    def update_replacement(
        self, device_id: str, replacement_id: str, ts: datetime | None = None, **fields: Any
    ) -> dict[str, Any] | None:
        entry = self.get_replacement(device_id, replacement_id)
        if entry is None:
            return None
        if ts is not None:
            entry["ts"] = dt_util.as_utc(ts).isoformat()
            self.devices[device_id]["replacements"].sort(key=lambda r: r["ts"])
        entry.update((k, v) for k, v in fields.items() if k in REPLACEMENT_DEFAULTS)
        self.save()
        return entry

    def latest_replacement(self, device_id: str) -> dict[str, Any] | None:
        rec = self.get(device_id)
        return rec["replacements"][-1] if rec and rec["replacements"] else None

    def brands(self) -> list[str]:
        """Every brand used so far, one spelling per brand (the most used), A–Z."""
        counts: dict[str, dict[str, int]] = {}
        for rec in self.devices.values():
            for rep in rec["replacements"]:
                if brand := rep.get("brand"):
                    spellings = counts.setdefault(brand.casefold(), {})
                    spellings[brand] = spellings.get(brand, 0) + 1
        names = [max(s, key=lambda b: (s[b], b)) for s in counts.values()]
        return sorted(names, key=str.casefold)

    def last_brand_by_type(self) -> dict[str, str]:
        """Battery type -> brand of the most recent change with that type."""
        latest: dict[str, tuple[str, str]] = {}
        for rec in self.devices.values():
            for rep in rec["replacements"]:
                btype, brand = rep.get("battery_type"), rep.get("brand")
                if btype and brand and (btype not in latest or rep["ts"] > latest[btype][0]):
                    latest[btype] = (rep["ts"], brand)
        return {btype: brand for btype, (_ts, brand) in sorted(latest.items())}

    def delete_replacement(self, device_id: str, replacement_id: str) -> bool:
        rec = self.get(device_id)
        if rec is None:
            return False
        before = len(rec["replacements"])
        rec["replacements"] = [r for r in rec["replacements"] if r["id"] != replacement_id]
        if len(rec["replacements"]) != before:
            self.save()
            return True
        return False

    def undo_last(self, device_id: str) -> dict[str, Any] | None:
        """Remove the newest entry by timestamp (not necessarily the last one added).

        To undo a specific change, delete it by ID (the card does this).
        """
        rec = self.get(device_id)
        if rec is None or not rec["replacements"]:
            return None
        removed = rec["replacements"].pop()  # sorted by ts, last = newest
        self.save()
        return removed

    # ----- config --------------------------------------------------------

    def set_config(self, device_id: str, values: dict[str, Any]) -> None:
        rec, _ = self.ensure(device_id)
        for key, value in values.items():
            if key in DEVICE_CONFIG_KEYS:
                rec["config"][key] = value
        self.save()

    def set_ignored(self, device_id: str, ignored: bool) -> None:
        rec, _ = self.ensure(device_id)
        if rec["ignored"] != ignored:
            rec["ignored"] = ignored
            self.save()

    # ----- migration -----------------------------------------------------

    def migrate(self, from_id: str, to_id: str, replace: bool = False) -> int:
        """Move history + config from one record to another. Returns #entries moved."""
        if from_id == to_id:
            # src and dst would be the same record: clearing src would erase the history
            raise ValueError("Cannot migrate a device's history to itself")
        src = self.get(from_id)
        if src is None:
            return 0
        dst, _ = self.ensure(to_id)
        if replace:
            dst["replacements"] = []
        known = {r["id"] for r in dst["replacements"]}
        moved = 0
        for rep in src["replacements"]:
            if rep["id"] in known:
                continue
            dst["replacements"].append({**rep, "source": rep.get("source") or SOURCE_MIGRATED})
            moved += 1
        dst["replacements"].sort(key=lambda r: r["ts"])
        for key, value in src["config"].items():
            if key == "primary_entity":
                continue
            if dst["config"].get(key) is None and value is not None:
                dst["config"][key] = value
        dst["migration_dismissed"] = True
        src["replacements"] = []
        if src.get("orphaned_at"):
            self.devices.pop(from_id, None)
        self.save()
        return moved
