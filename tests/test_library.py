"""Battery Notes library matching (pure Python, no hass needed)."""

import pytest

from custom_components.battery_log.library import BatteryLibrary


@pytest.fixture(scope="module")
def library() -> BatteryLibrary:
    return BatteryLibrary(
        {
            "ignored_domains": ["unifi"],
            "devices": [
                {"manufacturer": "Aqara", "model": "Motion sensor P1", "model_id": "RTCGQ14LM",
                 "hw_version": "1", "battery_type": "CR2450", "battery_quantity": 2},
                {"manufacturer": "Aqara", "model": "Motion sensor P1 (RTCGQ14LM)",
                 "battery_type": "CR2450", "battery_quantity": 2},
                {"manufacturer": "Aqara", "model": "Door and window sensor", "model_id": "MCCGQ11LM",
                 "battery_type": "CR1632"},
                {"manufacturer": "IKEA of Sweden", "model": "Remote Control N2",
                 "battery_type": "AAA", "battery_quantity": 2},
                {"manufacturer": "Acme", "model": "TS02", "model_match_method": "startswith",
                 "battery_type": "CR2032"},
                {"manufacturer": "Acme", "model": "Ambiguous", "battery_type": "AA"},
                {"manufacturer": "Acme", "model": "Ambiguous", "battery_type": "AAA"},
                {"manufacturer": "Acme", "model": "Wired thing", "battery_type": "MANUAL"},
                {"manufacturer": "Broken"},  # invalid entries are skipped
            ],
        }
    )


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (("Aqara", "Motion sensor P1 (RTCGQ14LM)"), ("CR2450", 2)),
        (("aqara", "MOTION SENSOR P1 (rtcgq14lm)"), ("CR2450", 2)),  # case-insensitive
        (("Aqara", "Motion sensor P1", "RTCGQ14LM", "1"), ("CR2450", 2)),  # full match
        (("Aqara", "Door and window sensor", "MCCGQ11LM"), ("CR1632", 1)),
        (("IKEA of Sweden", "Remote Control N2"), ("AAA", 2)),
        (("Acme", "TS0201 rev B"), ("CR2032", 1)),  # startswith
    ],
)
def test_matches(library: BatteryLibrary, args, expected) -> None:
    s = library.lookup(*args)
    assert s is not None
    assert (s.battery_type, s.battery_quantity) == expected


@pytest.mark.parametrize(
    "args",
    [
        ("Aqara", "Motion sensor P1", "WRONG-ID"),  # model_id contradicts
        ("Nobody", "Nothing"),
        ("Acme", "Ambiguous"),  # conflicting entries -> no guess
        ("Acme", "Wired thing"),  # "manual" means no suggestion
        (None, "Remote Control N2"),
        ("IKEA of Sweden", "Remote Control N2", None, None, {"unifi"}),  # ignored domain
    ],
)
def test_no_match(library: BatteryLibrary, args) -> None:
    assert library.lookup(*args) is None


def test_invalid_entries_skipped(library: BatteryLibrary) -> None:
    assert len(library) == 8


def test_bundled_library_loads() -> None:
    lib = BatteryLibrary.load()
    assert len(lib) > 1000
    assert lib.source.get("license") == "MIT"
    assert lib.info()["credit"].startswith("Battery Notes")
