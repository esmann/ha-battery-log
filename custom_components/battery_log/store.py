"""Persistent battery-change history (.storage/battery_log)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
import uuid

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DEVICE_CONFIG_KEYS, SOURCE_MIGRATED, STORAGE_KEY, STORAGE_VERSION


def _empty_record() -> dict[str, Any]:
    return {
        "name_snapshot": None,
        "area_snapshot": None,
        "identifiers_snapshot": [],
        "ieee": None,
        "orphaned_at": None,
        "migration_dismissed": False,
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
        self, device_id: str, ts: datetime, source: str, note: str | None = None
    ) -> dict[str, Any]:
        rec, _ = self.ensure(device_id)
        entry = {
            "id": uuid.uuid4().hex,
            "ts": dt_util.as_utc(ts).isoformat(),
            "source": source,
            "note": note,
        }
        rec["replacements"].append(entry)
        rec["replacements"].sort(key=lambda r: r["ts"])
        self.save()
        return entry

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
        """Remove the most recently *added* button/manual entry (by timestamp)."""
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

    # ----- migration -----------------------------------------------------

    def migrate(self, from_id: str, to_id: str, replace: bool = False) -> int:
        """Move history + config from one record to another. Returns #entries moved."""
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
