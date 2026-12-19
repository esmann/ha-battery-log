"""Battery type lookup using the vendored Battery Notes device library.

The library data (library/library.json) is from Battery Notes by Andrew Jackson,
MIT licensed — see library/README.md and library/LICENSE. The matching rules
below mirror Battery Notes' own so a device gets the same suggestion in both.
This module has no Home Assistant imports so it can be tested standalone.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any

LIBRARY_DIR = Path(__file__).parent / "library"
CREDIT = "Battery Notes device library by Andrew Jackson (MIT)"
UPSTREAM_URL = "https://github.com/andrew-codechimp/HA-Battery-Notes"


@dataclass(frozen=True, slots=True)
class LibraryEntry:
    manufacturer: str
    model: str
    battery_type: str
    battery_quantity: int = 1
    model_id: str | None = None
    hw_version: str | None = None
    model_match_method: str | None = None

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> LibraryEntry | None:
        try:
            if not all(isinstance(data.get(k), str) and data[k] for k in ("manufacturer", "model", "battery_type")):
                return None
            qty = data.get("battery_quantity", 1)
            if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
                return None
            return cls(
                manufacturer=data["manufacturer"],
                model=data["model"],
                battery_type=data["battery_type"],
                battery_quantity=qty,
                model_id=data.get("model_id") or None,
                hw_version=data.get("hw_version") or None,
                model_match_method=data.get("model_match_method") or None,
            )
        except (AttributeError, TypeError):
            return None


@dataclass(frozen=True, slots=True)
class Suggestion:
    battery_type: str
    battery_quantity: int
    matched_model: str


def _cf(value: str | None) -> str:
    return (value or "").casefold()


def _basic_match(entry: LibraryEntry, model: str | None) -> bool:
    lib, dev = _cf(entry.model), _cf(model)
    match entry.model_match_method:
        case "startswith":
            return dev.startswith(lib)
        case "endswith":
            return dev.endswith(lib)
        case "contains":
            return lib in dev
        case None:
            return lib == dev
    return False


class BatteryLibrary:
    def __init__(self, data: dict[str, Any]) -> None:
        self.source: dict[str, Any] = {}
        self.ignored_domains = {_cf(d) for d in data.get("ignored_domains", [])}
        self.by_manufacturer: dict[str, list[LibraryEntry]] = {}
        for raw in data.get("devices", []):
            if isinstance(raw, dict) and (entry := LibraryEntry.from_json(raw)) is not None:
                self.by_manufacturer.setdefault(_cf(entry.manufacturer), []).append(entry)

    @classmethod
    def load(cls, directory: Path = LIBRARY_DIR) -> BatteryLibrary:
        """Blocking file read — call from an executor inside HA."""
        lib = cls(json.loads((directory / "library.json").read_text(encoding="utf-8")))
        try:
            lib.source = json.loads((directory / "SOURCE.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            lib.source = {}
        return lib

    def info(self) -> dict[str, Any]:
        """Credit + provenance, shown in the card."""
        return {
            "credit": CREDIT,
            "url": UPSTREAM_URL,
            "device_count": len(self),
            "commit_date": self.source.get("commit_date"),
            "commit": self.source.get("commit"),
        }

    def __len__(self) -> int:
        return sum(len(v) for v in self.by_manufacturer.values())

    def lookup(
        self,
        manufacturer: str | None,
        model: str | None,
        model_id: str | None = None,
        hw_version: str | None = None,
        domains: set[str] | None = None,
    ) -> Suggestion | None:
        if not manufacturer or not model:
            return None
        if domains and all(_cf(d) in self.ignored_domains for d in domains):
            return None
        candidates = [
            e for e in self.by_manufacturer.get(_cf(manufacturer), []) if _basic_match(e, model)
        ]
        if not candidates:
            return None

        if model_id is None and hw_version is None:
            # Prefer generic entries when the device has no model_id/hw_version
            generic = [e for e in candidates if e.model_id is None and e.hw_version is None]
            candidates = generic or candidates
        else:
            # Drop entries whose model_id/hw_version contradict the device
            candidates = [
                e
                for e in candidates
                if not (model_id is None and e.model_id is not None)
                and not (hw_version is None and e.hw_version is not None)
                and not (model_id is not None and e.model_id is not None and _cf(e.model_id) != _cf(model_id))
                and not (hw_version is not None and e.hw_version is not None and _cf(e.hw_version) != _cf(hw_version))
            ]
            if not candidates:
                return None

        if len(candidates) > 1:
            partial = [e for e in candidates if self._partial(e, model_id, hw_version)]
            if partial:
                candidates = partial
                if len(candidates) > 1:
                    full = [
                        e
                        for e in candidates
                        if _cf(e.hw_version) == _cf(hw_version) and _cf(e.model_id) == _cf(model_id)
                    ]
                    candidates = full or candidates

        first = candidates[0]
        if any(e != first for e in candidates[1:]):
            return None  # ambiguous → no suggestion rather than a wrong one
        if _cf(first.battery_type) == "manual":
            return None
        return Suggestion(first.battery_type, first.battery_quantity, first.model)

    @staticmethod
    def _partial(e: LibraryEntry, model_id: str | None, hw_version: str | None) -> bool:
        if model_id is None and hw_version is None:
            return e.model_id is None and e.hw_version is None
        if hw_version is not None and model_id is not None:
            if _cf(e.hw_version) == _cf(hw_version) and _cf(e.model_id) == _cf(model_id):
                return True
        if hw_version is not None and _cf(e.hw_version) == _cf(hw_version):
            return True
        return model_id is not None and _cf(e.model_id) == _cf(model_id)
