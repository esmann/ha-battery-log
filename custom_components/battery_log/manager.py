"""Runtime core: discovers battery devices, evaluates level/low/dead, owns history."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging
import re
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.util import dt as dt_util, slugify

from .const import (
    CONF_DEAD_GRACE,
    CONF_EXCLUDE_DEVICES,
    CONF_EXCLUDE_LABEL,
    CONF_LOW_THRESHOLD,
    CONF_REPAIRS,
    CONF_USE_LIBRARY,
    DEFAULT_DEAD_GRACE,
    DEFAULT_EXCLUDE_LABEL,
    DEFAULT_LOW_THRESHOLD,
    DEFAULT_REPAIRS,
    DEFAULT_USE_LIBRARY,
    DOMAIN,
    EVENT_REPLACED,
    EVENT_REPLACEMENT_UPDATED,
    KIND_BINARY,
    KIND_PERCENT,
    KIND_VOLTAGE,
    NO_AREA,
    SIGNAL_NEW_DEVICE,
    SIGNAL_REMOVED_DEVICE,
    SIGNAL_UPDATE,
    START_AUTO,
    START_LOOKBACK,
    START_MANUAL,
    START_WINDOW,
    signal_device,
)
from .library import BatteryLibrary, Suggestion
from .store import BatteryLogStore

_LOGGER = logging.getLogger(__name__)

_IEEE_COLON = re.compile(r"^(?:[0-9a-f]{2}:){7}[0-9a-f]{2}$")
_IEEE_HEX = re.compile(r"^(?:zigbee2mqtt_)?0x([0-9a-f]{16})$")
_KIND_PRIORITY = {KIND_PERCENT: 0, KIND_VOLTAGE: 1, KIND_BINARY: 2}


def normalize_ieee(pairs: list[tuple[str, str]] | list[list[str]]) -> str | None:
    """Extract a Zigbee IEEE address from device identifiers/connections.

    ZHA:  ("zha", "00:15:8d:00:01:a2:b3:c4") / ("zigbee", "00:15:...")
    Z2M:  ("mqtt", "zigbee2mqtt_0x00158d0001a2b3c4")
    """
    for _domain, value in pairs:
        val = str(value).lower()
        if _IEEE_COLON.match(val):
            return val.replace(":", "")
        if m := _IEEE_HEX.match(val):
            return m.group(1)
    return None


def clean_brand(value: str | None) -> str | None:
    """Trim and collapse whitespace; empty means no brand."""
    if not value:
        return None
    return " ".join(value.split()) or None


@dataclass
class TrackedDevice:
    """A device with at least one battery entity."""

    device_id: str
    name: str
    area: str
    area_id: str | None
    ieee: str | None
    primary_entity: str
    kind: str
    battery_entities: dict[str, str] = field(default_factory=dict)  # entity_id -> kind
    suggestion: Suggestion | None = None  # from the Battery Notes library


class BatteryLogManager:
    """Everything the entities, card, services and repairs talk to."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, store: BatteryLogStore) -> None:
        self.hass = hass
        self.entry = entry
        self.store = store
        self.devices: dict[str, TrackedDevice] = {}
        self._entity_to_device: dict[str, str] = {}
        self._unsub_state: CALLBACK_TYPE | None = None
        self._dead_timers: dict[str, CALLBACK_TYPE] = {}
        self._dead_issues: set[str] = set()
        self._unsubs: list[CALLBACK_TYPE] = []
        self.library: BatteryLibrary | None = None
        self._rescan_debouncer = Debouncer(
            hass, _LOGGER, cooldown=1.0, immediate=False, function=self._async_rescan
        )

    # ------------------------------------------------------------------ options

    @property
    def low_threshold(self) -> float:
        return float(self.entry.options.get(CONF_LOW_THRESHOLD, DEFAULT_LOW_THRESHOLD))

    @property
    def dead_grace(self) -> float:
        return float(self.entry.options.get(CONF_DEAD_GRACE, DEFAULT_DEAD_GRACE))

    @property
    def repairs_enabled(self) -> bool:
        return bool(self.entry.options.get(CONF_REPAIRS, DEFAULT_REPAIRS))

    # ---------------------------------------------------------------- lifecycle

    async def async_setup(self) -> None:
        """Load storage and do the first scan (no signals yet; platforms not set up)."""
        await self.store.async_load()
        if self.entry.options.get(CONF_USE_LIBRARY, DEFAULT_USE_LIBRARY):
            try:
                self.library = await self.hass.async_add_executor_job(BatteryLibrary.load)
                _LOGGER.debug("Loaded battery library with %d devices", len(self.library))
            except (OSError, ValueError) as err:
                _LOGGER.warning("Could not load the battery library: %s", err)
        self._scan(initial=True)

    @callback
    def async_start(self) -> None:
        """Start listening once the platforms have added their entities."""
        self._unsubs.append(
            self.hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, self._on_device_registry)
        )
        self._unsubs.append(
            self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._on_registry_change)
        )
        self._unsubs.append(
            self.hass.bus.async_listen(ar.EVENT_AREA_REGISTRY_UPDATED, self._on_registry_change)
        )
        self._resubscribe_states()
        for device_id in self.devices:
            self._schedule_dead_timer(device_id)
            self._sync_dead_issue(device_id)

    @callback
    def async_stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._unsub_state:
            self._unsub_state()
            self._unsub_state = None
        for cancel in self._dead_timers.values():
            cancel()
        self._dead_timers.clear()
        self._rescan_debouncer.async_cancel()

    # ---------------------------------------------------------------- discovery

    def _is_excluded(self, device: dr.DeviceEntry) -> bool:
        if device.id in self.entry.options.get(CONF_EXCLUDE_DEVICES, []):
            return True
        label = self.entry.options.get(CONF_EXCLUDE_LABEL, DEFAULT_EXCLUDE_LABEL)
        return bool(label) and slugify(label) in device.labels

    @staticmethod
    def _battery_kind(ent: er.RegistryEntry) -> str | None:
        if ent.platform == DOMAIN or ent.disabled_by is not None:
            return None
        device_class = ent.device_class or ent.original_device_class
        if ent.domain == "sensor" and device_class == "battery":
            return KIND_PERCENT
        if ent.domain == "binary_sensor" and device_class == "battery":
            return KIND_BINARY
        if ent.domain == "sensor" and device_class == "voltage":
            hay = " ".join(
                filter(None, [ent.entity_id, ent.original_name, ent.name, ent.translation_key])
            ).lower()
            if "battery" in hay:
                return KIND_VOLTAGE
        return None

    def _scan(self, initial: bool = False) -> None:
        """Rebuild the tracked device set from the registries."""
        dev_reg = dr.async_get(self.hass)
        ent_reg = er.async_get(self.hass)
        area_reg = ar.async_get(self.hass)

        candidates: dict[str, dict[str, str]] = {}
        for ent in ent_reg.entities.values():
            if ent.device_id is None:
                continue
            if (kind := self._battery_kind(ent)) is not None:
                candidates.setdefault(ent.device_id, {})[ent.entity_id] = kind

        new_devices: dict[str, TrackedDevice] = {}
        for device_id, entities in candidates.items():
            device = dev_reg.async_get(device_id)
            if device is None or self._is_excluded(device):
                continue
            if any(ident[0] == DOMAIN for ident in device.identifiers):
                continue
            rec, _ = self.store.ensure(device_id)
            override = rec["config"].get("primary_entity")
            if override in entities:
                primary = override
            else:
                primary = min(entities, key=lambda e: (_KIND_PRIORITY[entities[e]], e))
            area_id = device.area_id
            if area_id is None and (pent := ent_reg.async_get(primary)) is not None:
                area_id = pent.area_id
            area = area_reg.async_get_area(area_id) if area_id else None
            pairs = [list(p) for p in (*device.identifiers, *device.connections)]
            suggestion = None
            if self.library is not None:
                owner = self.hass.config_entries.async_get_entry(device.config_entry_id)
                domains = {owner.domain} if owner is not None else None
                suggestion = self.library.lookup(
                    device.manufacturer, device.model, device.model_id, device.hw_version, domains
                )
            td = TrackedDevice(
                device_id=device_id,
                name=device.name_by_user or device.name or device_id,
                area=area.name if area else NO_AREA,
                area_id=area.id if area else None,
                ieee=normalize_ieee(pairs),
                primary_entity=primary,
                kind=entities[primary],
                battery_entities=entities,
                suggestion=suggestion,
            )
            new_devices[device_id] = td
            # keep snapshots fresh so orphans can still be shown by name
            if (
                rec["name_snapshot"] != td.name
                or rec["area_snapshot"] != td.area
                or rec["identifiers_snapshot"] != pairs
                or rec["ieee"] != td.ieee
                or rec["orphaned_at"] is not None
            ):
                rec.update(
                    name_snapshot=td.name,
                    area_snapshot=td.area,
                    identifiers_snapshot=pairs,
                    ieee=td.ieee,
                    orphaned_at=None,
                )
                self.store.save()

        added = new_devices.keys() - self.devices.keys()
        removed = self.devices.keys() - new_devices.keys()
        self.devices = new_devices
        self._entity_to_device = {
            eid: d.device_id for d in new_devices.values() for eid in d.battery_entities
        }

        # Store records for devices that no longer exist at all -> orphan / drop
        for device_id in list(self.store.devices):
            if device_id in new_devices:
                continue
            rec = self.store.devices[device_id]
            if dev_reg.async_get(device_id) is None:
                if rec["replacements"]:
                    if rec["orphaned_at"] is None:
                        rec["orphaned_at"] = dt_util.utcnow().isoformat()
                        self.store.save()
                        self._offer_migration_for_orphan(device_id)
                else:
                    self.store.remove(device_id)

        for device_id in removed:
            self._untrack(device_id)
        self._prune_stale_entities()

        if initial:
            return

        for device_id in added:
            async_dispatcher_send(self.hass, SIGNAL_NEW_DEVICE, device_id)
            self._offer_migration_for_new(device_id)
            self._schedule_dead_timer(device_id)
        self._resubscribe_states()
        for device_id in self.devices:
            async_dispatcher_send(self.hass, signal_device(device_id))
        async_dispatcher_send(self.hass, SIGNAL_UPDATE)

    def _untrack(self, device_id: str) -> None:
        """Device is no longer a battery device (excluded / entities gone)."""
        if cancel := self._dead_timers.pop(device_id, None):
            cancel()
        self._delete_issue(f"dead_{device_id}")
        self._dead_issues.discard(device_id)
        async_dispatcher_send(self.hass, SIGNAL_REMOVED_DEVICE, device_id)
        ent_reg = er.async_get(self.hass)
        for ent in er.async_entries_for_config_entry(ent_reg, self.entry.entry_id):
            if ent.device_id == device_id:
                ent_reg.async_remove(ent.entity_id)

    def _prune_stale_entities(self) -> None:
        """Remove our per-device entities for devices we no longer track
        (e.g. excluded while HA was down / before an options reload)."""
        ent_reg = er.async_get(self.hass)
        hub_prefix = f"{self.entry.entry_id}_"
        for ent in er.async_entries_for_config_entry(ent_reg, self.entry.entry_id):
            if ent.unique_id.startswith(hub_prefix):
                continue
            if ent.device_id not in self.devices:
                ent_reg.async_remove(ent.entity_id)

    async def _async_rescan(self) -> None:
        self._scan()

    @callback
    def _on_registry_change(self, _event: Event) -> None:
        self.hass.async_create_task(self._rescan_debouncer.async_call())

    @callback
    def _on_device_registry(self, event: Event) -> None:
        self.hass.async_create_task(self._rescan_debouncer.async_call())

    def _resubscribe_states(self) -> None:
        if self._unsub_state:
            self._unsub_state()
            self._unsub_state = None
        if self._entity_to_device:
            self._unsub_state = async_track_state_change_event(
                self.hass, list(self._entity_to_device), self._on_state_change
            )

    @callback
    def _on_state_change(self, event: Event) -> None:
        device_id = self._entity_to_device.get(event.data["entity_id"])
        if device_id is None:
            return
        self._schedule_dead_timer(device_id)
        self._capture_start(device_id)
        self.notify(device_id)

    def _capture_start(self, device_id: str) -> None:
        """Record the new battery's starting level from the sensor (see START_WINDOW).

        Every pending entry is handled on its own: expired windows are closed, and the
        current reading goes to the entry of the battery that was in the device when
        the reading came in, i.e. the newest change at or before it (allowing for
        START_LOOKBACK). That is not necessarily the newest entry overall: history may
        hold a future-dated change, or a past change recorded after a newer one.
        """
        rec = self.store.get(device_id)
        if rec is None:
            return
        pending = [r for r in rec["replacements"] if r.get("start_level_pending_until")]
        if not pending:
            return
        now = dt_util.utcnow()
        changed = False
        for entry in pending:
            if now >= dt_util.parse_datetime(entry["start_level_pending_until"]):
                entry["start_level_pending_until"] = None  # window closed
                changed = True

        td = self.devices.get(device_id)
        state = self.hass.states.get(td.primary_entity) if td else None
        target: dict[str, Any] | None = None
        if state is not None:
            seen = state.last_changed + START_LOOKBACK
            for entry in rec["replacements"]:  # sorted by ts
                if dt_util.parse_datetime(entry["ts"]) <= seen:
                    target = entry
        if target is not None and target.get("start_level_pending_until"):
            view = self.view(device_id)
            captured = False
            for field_name, value in (("start_level", view["level"]), ("start_voltage", view["voltage"])):
                if value is not None and (target[field_name] is None or value > target[field_name]):
                    target[field_name] = round(value, 2)
                    captured = True
            if captured:
                target["start_level_source"] = START_AUTO
                changed = True
        if changed:
            self.store.save()

    # --------------------------------------------------------------- evaluation

    def view(self, device_id: str) -> dict[str, Any] | None:
        """Everything the UI/entities need for one device."""
        td = self.devices.get(device_id)
        if td is None:
            return None
        rec, _ = self.store.ensure(device_id)
        cfg = rec["config"]
        threshold = cfg["low_threshold"] if cfg["low_threshold"] is not None else self.low_threshold
        grace = cfg["dead_grace_min"] if cfg["dead_grace_min"] is not None else self.dead_grace

        state = self.hass.states.get(td.primary_entity)
        raw = state.state if state else None
        level: float | None = None
        voltage: float | None = None
        low = False
        display = "—"
        if raw not in (None, STATE_UNAVAILABLE, STATE_UNKNOWN):
            try:
                if td.kind == KIND_PERCENT:
                    level = float(raw)
                    display = f"{level:.0f} %"
                elif td.kind == KIND_VOLTAGE:
                    voltage = float(raw)
                    display = f"{voltage:.2f} V"
                    vmin, vmax = cfg["voltage_min"], cfg["voltage_max"]
                    if vmin is not None and vmax is not None and vmax > vmin:
                        level = max(0.0, min(100.0, (voltage - vmin) / (vmax - vmin) * 100))
                        display = f"{level:.0f} % ({voltage:.2f} V)"
                else:
                    low = raw == STATE_ON
                    display = "Low" if low else "OK"
            except ValueError:
                display = raw
        if level is not None and level <= threshold:
            low = True
        for eid, kind in td.battery_entities.items():
            if kind == KIND_BINARY and eid != td.primary_entity:
                if (st := self.hass.states.get(eid)) and st.state == STATE_ON:
                    low = True

        dead = False
        unavailable_since: datetime | None = None
        if state is not None and raw == STATE_UNAVAILABLE:
            unavailable_since = state.last_changed
            dead = dt_util.utcnow() - unavailable_since >= timedelta(minutes=grace)

        # Battery type: a manual setting always wins over the library suggestion
        sugg = td.suggestion
        if cfg["battery_type"]:
            battery_type, type_source = cfg["battery_type"], "manual"
            battery_qty = cfg["battery_qty"]
        elif sugg is not None:
            battery_type, type_source = sugg.battery_type, "library"
            battery_qty = cfg["battery_qty"] if cfg["battery_qty"] is not None else sugg.battery_quantity
        else:
            battery_type, type_source, battery_qty = None, None, cfg["battery_qty"]

        history = rec["replacements"]
        stamps = [dt_util.parse_datetime(r["ts"]) for r in history]
        stamps = [s for s in stamps if s is not None]
        last = stamps[-1] if stamps else None
        avg_days: float | None = None
        next_predicted: datetime | None = None
        if len(stamps) >= 2:
            gaps = [(b - a).total_seconds() for a, b in zip(stamps, stamps[1:])]
            avg = sum(gaps) / len(gaps)
            avg_days = round(avg / 86400, 1)
            next_predicted = last + timedelta(seconds=avg)

        return {
            "device_id": device_id,
            "ignored": bool(rec["ignored"]),
            "name": td.name,
            "area": td.area,
            "area_id": td.area_id,
            "ieee": td.ieee,
            "kind": td.kind,
            "primary_entity": td.primary_entity,
            "battery_entities": list(td.battery_entities),
            "state": raw,
            "level": level,
            "voltage": voltage,
            "display": "Dead" if dead else display,
            "low": low and not dead,
            "dead": dead,
            "unavailable_since": unavailable_since.isoformat() if unavailable_since else None,
            "threshold": threshold,
            "dead_grace_min": grace,
            "config": dict(cfg),
            "battery_type": battery_type,
            "battery_qty": battery_qty,
            "battery_type_source": type_source,
            "library_battery_type": sugg.battery_type if sugg else None,
            "library_battery_qty": sugg.battery_quantity if sugg else None,
            "library_model": sugg.matched_model if sugg else None,
            "last_replaced": last.isoformat() if last else None,
            "replacement_count": len(stamps),
            "avg_interval_days": avg_days,
            "next_predicted": next_predicted.isoformat() if next_predicted else None,
            "last_brand": history[-1]["brand"] if history else None,
            "last_start_level": history[-1]["start_level"] if history else None,
            "last_start_voltage": history[-1]["start_voltage"] if history else None,
            "replacements": history,
        }

    def views(self, include_ignored: bool = False) -> list[dict[str, Any]]:
        out = [
            v
            for d in self.devices
            if (v := self.view(d)) is not None and (include_ignored or not v["ignored"])
        ]
        out.sort(key=lambda v: (v["area"].lower(), v["name"].lower()))
        return out

    def library_info(self) -> dict[str, Any] | None:
        return self.library.info() if self.library is not None else None

    def orphans(self) -> list[dict[str, Any]]:
        return [
            {
                "device_id": device_id,
                "name": rec["name_snapshot"],
                "area": rec["area_snapshot"],
                "ieee": rec["ieee"],
                "orphaned_at": rec["orphaned_at"],
                "replacement_count": len(rec["replacements"]),
            }
            for device_id, rec in self.store.devices.items()
            if rec["orphaned_at"] and rec["replacements"]
        ]

    def shopping_list(self) -> dict[str, int]:
        items: dict[str, int] = {}
        for v in self.views():
            if (v["dead"] or v["low"]) and v["battery_type"]:
                items[v["battery_type"]] = items.get(v["battery_type"], 0) + int(v["battery_qty"] or 1)
        return dict(sorted(items.items()))

    # ------------------------------------------------------------ notifications

    @callback
    def notify(self, device_id: str | None = None) -> None:
        if device_id is not None:
            self._sync_dead_issue(device_id)
            async_dispatcher_send(self.hass, signal_device(device_id))
        async_dispatcher_send(self.hass, SIGNAL_UPDATE)

    def _schedule_dead_timer(self, device_id: str) -> None:
        if cancel := self._dead_timers.pop(device_id, None):
            cancel()
        view = self.view(device_id)
        if view is None or view["dead"] or view["unavailable_since"] is None:
            return
        since = dt_util.parse_datetime(view["unavailable_since"])
        due = since + timedelta(minutes=view["dead_grace_min"]) - dt_util.utcnow()

        @callback
        def _fire(_now: datetime) -> None:
            self._dead_timers.pop(device_id, None)
            self.notify(device_id)

        self._dead_timers[device_id] = async_call_later(
            self.hass, max(due.total_seconds(), 0) + 1, _fire
        )

    # ------------------------------------------------------------------ repairs

    def _delete_issue(self, issue_id: str) -> None:
        ir.async_delete_issue(self.hass, DOMAIN, issue_id)

    def _sync_dead_issue(self, device_id: str) -> None:
        view = self.view(device_id)
        should = bool(view and view["dead"] and not view["ignored"] and self.repairs_enabled)
        if should and device_id not in self._dead_issues:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                f"dead_{device_id}",
                is_fixable=False,
                is_persistent=False,
                config_entry_id=self.entry.entry_id,
                severity=ir.IssueSeverity.WARNING,
                translation_key="device_dead",
                translation_placeholders={"name": view["name"], "area": view["area"]},
            )
            self._dead_issues.add(device_id)
        elif not should and device_id in self._dead_issues:
            self._delete_issue(f"dead_{device_id}")
            self._dead_issues.discard(device_id)

    def _offer_migration_for_new(self, device_id: str) -> None:
        """A newly tracked device appeared: is there history it could inherit?"""
        rec = self.store.get(device_id)
        if (
            rec is None
            or rec["replacements"]
            or rec["migration_dismissed"]
            or rec["ignored"]
            or device_id not in self.devices
        ):
            return
        td = self.devices[device_id]
        if td.ieee:
            for src_id, src in self.store.devices.items():
                if src_id != device_id and src["ieee"] == td.ieee and src["replacements"]:
                    self._create_migration_issue(src_id, device_id)
                    return
        if self.orphans():
            self._create_migration_issue(None, device_id)

    def _offer_migration_for_orphan(self, orphan_id: str) -> None:
        """A device with history vanished: did its successor already show up?"""
        orphan = self.store.get(orphan_id)
        if orphan is None or not orphan["ieee"]:
            return
        for device_id, td in self.devices.items():
            rec = self.store.get(device_id)
            if (
                td.ieee == orphan["ieee"]
                and rec is not None
                and not rec["replacements"]
                and not rec["migration_dismissed"]
                and not rec["ignored"]
            ):
                self._create_migration_issue(orphan_id, device_id)

    def _create_migration_issue(self, from_id: str | None, to_id: str) -> None:
        to_name = self.devices[to_id].name if to_id in self.devices else to_id
        if from_id is not None:
            src = self.store.get(from_id) or {}
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                f"migrate_{to_id}",
                is_fixable=True,
                is_persistent=True,
                config_entry_id=self.entry.entry_id,
                severity=ir.IssueSeverity.WARNING,
                translation_key="migrate_ieee",
                translation_placeholders={
                    "from_name": src.get("name_snapshot") or from_id,
                    "to_name": to_name,
                    "count": str(len(src.get("replacements", []))),
                },
                data={"from_id": from_id, "to_id": to_id},
            )
        else:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                f"migrate_{to_id}",
                is_fixable=True,
                is_persistent=True,
                config_entry_id=self.entry.entry_id,
                severity=ir.IssueSeverity.WARNING,
                translation_key="migrate_pick",
                translation_placeholders={"to_name": to_name},
                data={"from_id": None, "to_id": to_id},
            )

    # ------------------------------------------------------------------ actions

    def _require(self, device_id: str) -> None:
        if device_id not in self.devices and self.store.get(device_id) is None:
            raise KeyError(device_id)

    @staticmethod
    def _pending_until(view: dict[str, Any] | None, ts: datetime) -> str | None:
        """End of the automatic start-level window for a change at ts, if still open."""
        if view is None or view["kind"] == KIND_BINARY or dt_util.utcnow() >= ts + START_WINDOW:
            return None
        return (dt_util.as_utc(ts) + START_WINDOW).isoformat()

    @staticmethod
    def _event_data(device_id: str, entry: dict[str, Any]) -> dict[str, Any]:
        return {
            "device_id": device_id,
            "replacement_id": entry["id"],
            "ts": entry["ts"],
            "source": entry["source"],
            "note": entry["note"],
            "brand": entry["brand"],
            "battery_type": entry["battery_type"],
            "start_level": entry["start_level"],
            "start_voltage": entry["start_voltage"],
            "start_level_source": entry["start_level_source"],
        }

    @callback
    def record_replacement(
        self,
        device_id: str,
        ts: datetime | None,
        source: str,
        note: str | None = None,
        brand: str | None = None,
        start_level: float | None = None,
        start_voltage: float | None = None,
    ) -> dict[str, Any]:
        self._require(device_id)
        ts = ts or dt_util.utcnow()
        fields: dict[str, Any] = {"note": note or None, "brand": clean_brand(brand)}
        view = self.view(device_id)
        if view is not None:
            # copy what the device takes now, so stats per type stay right later
            fields["battery_type"] = view["battery_type"]
            fields["battery_qty"] = view["battery_qty"]
        if start_level is not None or start_voltage is not None:
            fields["start_level"] = start_level
            fields["start_voltage"] = start_voltage
            fields["start_level_source"] = START_MANUAL
        elif (until := self._pending_until(view, ts)) is not None:
            fields["start_level_pending_until"] = until
        entry = self.store.add_replacement(device_id, ts, source, **fields)
        self._capture_start(device_id)  # the device may already have reported
        self.hass.bus.async_fire(EVENT_REPLACED, self._event_data(device_id, entry))
        self._dismiss_migration_offer(device_id)
        self.notify(device_id)
        return entry

    @callback
    def update_replacement(
        self, device_id: str, replacement_id: str, values: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Change an entry. Only keys present in values change; None clears."""
        self._require(device_id)
        fields: dict[str, Any] = {}
        if "note" in values:
            fields["note"] = values["note"] or None
        if "brand" in values:
            fields["brand"] = clean_brand(values["brand"])
        if "battery_type" in values:
            fields["battery_type"] = values["battery_type"] or None
        current = self.store.get_replacement(device_id, replacement_id)
        typed = {k: values[k] for k in ("start_level", "start_voltage") if k in values}
        if typed and current is not None:
            fields.update(typed)
            fields["start_level_pending_until"] = None  # a typed value stops auto capture
            after = {k: typed.get(k, current[k]) for k in ("start_level", "start_voltage")}
            if any(v is not None for v in typed.values()):
                fields["start_level_source"] = START_MANUAL
            elif all(v is None for v in after.values()):
                fields["start_level_source"] = None
        ts = values.get("timestamp")
        if ts is not None and not typed and current and current["start_level_pending_until"]:
            # still being read: move the window with the change (or close it if it has passed)
            fields["start_level_pending_until"] = self._pending_until(self.view(device_id), ts)
        before = dict(current) if current is not None else None
        entry = self.store.update_replacement(device_id, replacement_id, ts, **fields)
        if entry is not None:
            self._capture_start(device_id)
            changed = sorted(k for k in entry if before is not None and entry[k] != before.get(k))
            if changed:
                self.hass.bus.async_fire(
                    EVENT_REPLACEMENT_UPDATED, {**self._event_data(device_id, entry), "changed": changed}
                )
            self.notify(device_id)
        return entry

    @callback
    def delete_replacement(self, device_id: str, replacement_id: str) -> bool:
        self._require(device_id)
        ok = self.store.delete_replacement(device_id, replacement_id)
        self.notify(device_id)
        return ok

    @callback
    def undo_last(self, device_id: str) -> dict[str, Any] | None:
        self._require(device_id)
        removed = self.store.undo_last(device_id)
        self.notify(device_id)
        return removed

    @callback
    def set_device_config(self, device_id: str, values: dict[str, Any]) -> None:
        self._require(device_id)
        primary_changed = "primary_entity" in values
        self.store.set_config(device_id, values)
        if primary_changed:
            self._scan()
        self._schedule_dead_timer(device_id)
        self.notify(device_id)

    @callback
    def set_ignored(self, device_id: str, ignored: bool) -> None:
        """Ignored devices stay tracked but leave the lists, totals and Repairs."""
        self._require(device_id)
        self.store.set_ignored(device_id, ignored)
        if ignored:
            # withdraw a pending history-migration offer (not dismissed: unignoring restores it)
            self._delete_issue(f"migrate_{device_id}")
        else:
            self._offer_migration_for_new(device_id)
        self.notify(device_id)

    @callback
    def migrate(self, from_id: str, to_id: str, replace: bool = False) -> int:
        if from_id == to_id:
            raise ValueError("Cannot migrate a device's history to itself")
        if self.store.get(from_id) is None:
            raise KeyError(from_id)
        self._require(to_id)
        moved = self.store.migrate(from_id, to_id, replace)
        self._delete_issue(f"migrate_{to_id}")
        self.notify(to_id)
        if from_id in self.devices:
            self.notify(from_id)
        return moved

    @callback
    def dismiss_migration(self, to_id: str) -> None:
        self._dismiss_migration_offer(to_id)

    def _dismiss_migration_offer(self, device_id: str) -> None:
        rec = self.store.get(device_id)
        if rec is not None and not rec["migration_dismissed"]:
            rec["migration_dismissed"] = True
            self.store.save()
        self._delete_issue(f"migrate_{device_id}")
