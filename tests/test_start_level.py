"""Battery brand and starting level on each battery change."""

from datetime import timedelta

import pytest
from pytest_homeassistant.common import async_capture_events

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.battery_log.const import (
    DOMAIN,
    EVENT_REPLACED,
    EVENT_REPLACEMENT_UPDATED,
    STORAGE_KEY,
    STORAGE_VERSION,
)

from .conftest import manager, view


async def _press(hass, device_id):
    button = er.async_get(hass).async_get_entity_id("button", DOMAIN, f"{device_id}_battery_replaced")
    await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)
    await hass.async_block_till_done()


def _last(entry, device_id):
    return view(entry, device_id)["replacements"][-1]


async def test_record_with_brand_and_typed_start_level(hass: HomeAssistant, add_device, setup_integration) -> None:
    dev = add_device("Door", "percent", 3)
    entry = await setup_integration()
    events = async_capture_events(hass, EVENT_REPLACED)
    await hass.services.async_call(
        DOMAIN, "set_device_config",
        {"device_id": dev.device_id, "battery_type": "CR2032", "battery_qty": 2}, blocking=True,
    )

    await hass.services.async_call(
        DOMAIN, "record_replacement",
        {"device_id": dev.device_id, "brand": "  Panasonic  ", "start_level": 97}, blocking=True,
    )

    rep = _last(entry, dev.device_id)
    assert rep["brand"] == "Panasonic"
    assert rep["start_level"] == 97
    assert rep["start_level_source"] == "manual"
    assert rep["start_level_pending_until"] is None
    # type and quantity are copied, so later setting changes don't rewrite history
    assert (rep["battery_type"], rep["battery_qty"]) == ("CR2032", 2)
    await hass.services.async_call(
        DOMAIN, "set_device_config", {"device_id": dev.device_id, "battery_type": "CR2450"}, blocking=True,
    )
    assert _last(entry, dev.device_id)["battery_type"] == "CR2032"

    assert events[-1].data["brand"] == "Panasonic"
    assert events[-1].data["start_level"] == 97
    v = view(entry, dev.device_id)
    assert (v["last_brand"], v["last_start_level"]) == ("Panasonic", 97)
    assert manager(entry).store.brands() == ["Panasonic"]
    assert manager(entry).store.last_brand_by_type() == {"CR2032": "Panasonic"}


async def test_start_level_read_from_sensor(hass, freezer, add_device, setup_integration) -> None:
    dev = add_device("Door", "percent", 3)
    entry = await setup_integration()
    freezer.tick(timedelta(hours=1))  # the old battery's 3 % is now well before the change

    await _press(hass, dev.device_id)
    rep = _last(entry, dev.device_id)
    assert rep["start_level"] is None
    assert rep["start_level_pending_until"] is not None

    for state, expected in (("95", 95), ("100", 100), ("98", 100)):  # highest reading wins
        hass.states.async_set(dev.entity_id, state, {"device_class": "battery", "unit_of_measurement": "%"})
        await hass.async_block_till_done()
        assert _last(entry, dev.device_id)["start_level"] == expected
    assert _last(entry, dev.device_id)["start_level_source"] == "auto"

    freezer.tick(timedelta(hours=25))  # window closed
    hass.states.async_set(dev.entity_id, "99", {"device_class": "battery", "unit_of_measurement": "%"})
    await hass.async_block_till_done()
    rep = _last(entry, dev.device_id)
    assert rep["start_level"] == 100
    assert rep["start_level_pending_until"] is None


async def test_reading_just_before_the_click_counts(hass, freezer, add_device, setup_integration) -> None:
    """Swap battery, device reports 100 %, then press Replaced a minute later."""
    dev = add_device("Door", "percent", 3)
    entry = await setup_integration()
    freezer.tick(timedelta(hours=1))
    hass.states.async_set(dev.entity_id, "100", {"device_class": "battery", "unit_of_measurement": "%"})
    await hass.async_block_till_done()
    freezer.tick(timedelta(minutes=2))

    await _press(hass, dev.device_id)
    assert _last(entry, dev.device_id)["start_level"] == 100


async def test_voltage_start(hass, add_device, setup_integration) -> None:
    dev = add_device("Remote", "voltage", 2.2)
    entry = await setup_integration()
    await _press(hass, dev.device_id)
    hass.states.async_set(dev.entity_id, "3.05", {"device_class": "voltage", "unit_of_measurement": "V"})
    await hass.async_block_till_done()
    rep = _last(entry, dev.device_id)
    assert rep["start_voltage"] == 3.05
    assert rep["start_level"] is None  # no voltage range set, so no %


async def test_capture_skips_a_future_dated_newer_entry(hass, freezer, add_device, setup_integration) -> None:
    """A reading goes to the change that is pending for it, not to the newest entry."""
    dev = add_device("Door", "percent", 3)
    entry = await setup_integration()
    freezer.tick(timedelta(hours=1))
    future = (dt_util.utcnow() + timedelta(days=2)).isoformat()
    await hass.services.async_call(
        DOMAIN, "record_replacement", {"device_id": dev.device_id, "timestamp": future, "note": "future"},
        blocking=True,
    )
    await _press(hass, dev.device_id)

    hass.states.async_set(dev.entity_id, "97", {"device_class": "battery", "unit_of_measurement": "%"})
    await hass.async_block_till_done()
    now_rep, future_rep = view(entry, dev.device_id)["replacements"]
    assert future_rep["note"] == "future" and future_rep["start_level"] is None
    assert (now_rep["start_level"], now_rep["start_level_source"]) == (97, "auto")


async def test_capture_for_a_past_change_recorded_later(hass, freezer, add_device, setup_integration) -> None:
    """A change recorded 2 h in the past still captures, and closes on its own window."""
    dev = add_device("Door", "percent", 3)
    entry = await setup_integration()
    freezer.tick(timedelta(hours=3))
    past = (dt_util.utcnow() - timedelta(hours=2)).isoformat()
    await hass.services.async_call(
        DOMAIN, "record_replacement", {"device_id": dev.device_id, "timestamp": past}, blocking=True,
    )
    hass.states.async_set(dev.entity_id, "99", {"device_class": "battery", "unit_of_measurement": "%"})
    await hass.async_block_till_done()
    assert _last(entry, dev.device_id)["start_level"] == 99

    freezer.tick(timedelta(hours=22, minutes=1))  # 24 h after the change, not after recording it
    hass.states.async_set(dev.entity_id, "100", {"device_class": "battery", "unit_of_measurement": "%"})
    await hass.async_block_till_done()
    rep = _last(entry, dev.device_id)
    assert rep["start_level"] == 99 and rep["start_level_pending_until"] is None


async def test_editing_the_time_moves_the_capture_window(hass, freezer, add_device, setup_integration) -> None:
    dev = add_device("Door", "percent", 3)
    entry = await setup_integration()
    freezer.tick(timedelta(hours=3))  # the old battery's reading stays before the moved time
    await _press(hass, dev.device_id)
    rep = _last(entry, dev.device_id)
    assert rep["start_level_pending_until"] is not None

    # moved 2 h back: still within 24 h, so the window now ends 24 h after the new time
    new_ts = dt_util.utcnow() - timedelta(hours=2)
    await hass.services.async_call(
        DOMAIN, "update_replacement",
        {"device_id": dev.device_id, "replacement_id": rep["id"], "timestamp": new_ts.isoformat()},
        blocking=True,
    )
    until = dt_util.parse_datetime(_last(entry, dev.device_id)["start_level_pending_until"])
    assert until == dt_util.as_utc(new_ts) + timedelta(hours=24)

    # moved a week back: no longer a fresh battery, so no more reading
    await hass.services.async_call(
        DOMAIN, "update_replacement",
        {"device_id": dev.device_id, "replacement_id": rep["id"],
         "timestamp": (dt_util.utcnow() - timedelta(days=7)).isoformat()},
        blocking=True,
    )
    assert _last(entry, dev.device_id)["start_level_pending_until"] is None
    hass.states.async_set(dev.entity_id, "100", {"device_class": "battery", "unit_of_measurement": "%"})
    await hass.async_block_till_done()
    assert _last(entry, dev.device_id)["start_level"] is None


async def test_voltage_can_be_typed_and_is_exposed(hass, add_device, setup_integration) -> None:
    dev = add_device("Remote", "voltage", 2.2)
    entry = await setup_integration()
    events = async_capture_events(hass, EVENT_REPLACED)
    await hass.services.async_call(
        DOMAIN, "record_replacement", {"device_id": dev.device_id, "start_voltage": 3.1}, blocking=True,
    )
    rep = _last(entry, dev.device_id)
    assert (rep["start_voltage"], rep["start_level_source"]) == (3.1, "manual")
    assert rep["start_level_pending_until"] is None
    assert events[-1].data["start_voltage"] == 3.1
    sensor = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{dev.device_id}_battery_last_replaced")
    assert hass.states.get(sensor).attributes["last_start_voltage"] == 3.1

    await hass.services.async_call(
        DOMAIN, "update_replacement",
        {"device_id": dev.device_id, "replacement_id": rep["id"], "start_voltage": 3.0}, blocking=True,
    )
    assert _last(entry, dev.device_id)["start_voltage"] == 3.0
    await hass.services.async_call(
        DOMAIN, "update_replacement",
        {"device_id": dev.device_id, "replacement_id": rep["id"], "start_voltage": None}, blocking=True,
    )
    rep = _last(entry, dev.device_id)
    assert rep["start_voltage"] is None and rep["start_level_source"] is None


async def test_update_fires_an_event(hass, add_device, setup_integration) -> None:
    dev = add_device("Door", "percent", 80)
    await setup_integration()
    events = async_capture_events(hass, EVENT_REPLACEMENT_UPDATED)
    res = await hass.services.async_call(
        DOMAIN, "record_replacement", {"device_id": dev.device_id, "timestamp": "2026-03-01 10:00"},
        blocking=True, return_response=True,
    )
    rep_id = res["replacement"]["id"]

    await hass.services.async_call(
        DOMAIN, "update_replacement",
        {"device_id": dev.device_id, "replacement_id": rep_id, "brand": "Varta", "start_level": 95},
        blocking=True,
    )
    assert len(events) == 1
    data = events[0].data
    assert (data["device_id"], data["replacement_id"], data["brand"], data["start_level"]) == (
        dev.device_id, rep_id, "Varta", 95,
    )
    assert data["start_level_source"] == "manual"
    assert data["changed"] == ["brand", "start_level", "start_level_source"]

    # nothing actually changes: no event
    await hass.services.async_call(
        DOMAIN, "update_replacement", {"device_id": dev.device_id, "replacement_id": rep_id, "brand": "Varta"},
        blocking=True,
    )
    assert len(events) == 1


async def test_past_change_is_not_measured(hass, add_device, setup_integration) -> None:
    dev = add_device("Door", "percent", 80)
    entry = await setup_integration()
    await hass.services.async_call(
        DOMAIN, "record_replacement", {"device_id": dev.device_id, "timestamp": "2026-01-01 10:00"}, blocking=True,
    )
    rep = _last(entry, dev.device_id)
    assert rep["start_level"] is None and rep["start_level_pending_until"] is None


async def test_update_replacement(hass, add_device, setup_integration) -> None:
    dev = add_device("Door", "percent", 80)
    entry = await setup_integration()
    await hass.services.async_call(
        DOMAIN, "record_replacement", {"device_id": dev.device_id, "timestamp": "2026-03-01 10:00"}, blocking=True,
    )
    await hass.services.async_call(DOMAIN, "record_replacement", {"device_id": dev.device_id}, blocking=True)
    newest = _last(entry, dev.device_id)

    await hass.services.async_call(
        DOMAIN, "update_replacement",
        {"device_id": dev.device_id, "replacement_id": newest["id"], "brand": "Varta", "start_level": 90},
        blocking=True,
    )
    rep = _last(entry, dev.device_id)
    assert (rep["brand"], rep["start_level"], rep["start_level_source"]) == ("Varta", 90, "manual")
    assert rep["start_level_pending_until"] is None
    hass.states.async_set(dev.entity_id, "100", {"device_class": "battery", "unit_of_measurement": "%"})
    await hass.async_block_till_done()
    assert _last(entry, dev.device_id)["start_level"] == 90  # typed value is kept

    # moving it before the other entry re-sorts the history
    await hass.services.async_call(
        DOMAIN, "update_replacement",
        {"device_id": dev.device_id, "replacement_id": newest["id"], "timestamp": "2026-01-01 10:00", "start_level": None},
        blocking=True,
    )
    reps = view(entry, dev.device_id)["replacements"]
    assert reps[0]["id"] == newest["id"] and reps[0]["start_level"] is None
    assert reps[0]["brand"] == "Varta"  # left out = kept

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "update_replacement", {"device_id": dev.device_id, "replacement_id": "nope"}, blocking=True,
        )


async def test_brand_list_merges_spellings(hass, add_device, setup_integration) -> None:
    dev = add_device("Door")
    entry = await setup_integration()
    for day, brand in enumerate(("Varta", "Varta", "varta", "ikea", "  "), start=1):
        await hass.services.async_call(
            DOMAIN, "record_replacement",
            {"device_id": dev.device_id, "brand": brand, "timestamp": f"2026-01-0{day} 10:00"}, blocking=True,
        )
    # the latest spelling wins, even over a more used one
    assert manager(entry).store.brands() == ["ikea", "varta"]
    assert _last(entry, dev.device_id)["brand"] is None  # blank = no brand

    await hass.services.async_call(
        DOMAIN, "record_replacement",
        {"device_id": dev.device_id, "brand": "VARTA", "timestamp": "2025-12-01 10:00"}, blocking=True,
    )
    assert manager(entry).store.brands() == ["ikea", "varta"]  # an older entry does not


async def test_old_entries_get_the_new_fields(hass, hass_storage, add_device, setup_integration) -> None:
    dev = add_device("Door")
    hass_storage[STORAGE_KEY] = {
        "version": STORAGE_VERSION,
        "key": STORAGE_KEY,
        "data": {
            "devices": {
                dev.device_id: {
                    "config": {},
                    "replacements": [
                        {"id": "a", "ts": "2026-01-01T00:00:00+00:00", "source": "button", "note": None}
                    ],
                }
            }
        },
    }
    entry = await setup_integration()
    rep = _last(entry, dev.device_id)
    assert rep["brand"] is None and rep["start_level"] is None and rep["battery_type"] is None
