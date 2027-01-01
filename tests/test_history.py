"""Battery-change history: services, button, averages, prediction, events."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant.common import async_capture_events

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.battery_log.const import DOMAIN, EVENT_REPLACED

from .conftest import view


async def _record(hass, device_id, ts=None, note=None):
    data = {"device_id": device_id}
    if ts is not None:
        data["timestamp"] = ts
    if note is not None:
        data["note"] = note
    await hass.services.async_call(DOMAIN, "record_replacement", data, blocking=True)


async def test_button_records_and_fires_event(hass: HomeAssistant, add_device, setup_integration) -> None:
    dev = add_device("Door")
    entry = await setup_integration()
    events = async_capture_events(hass, EVENT_REPLACED)
    button = er.async_get(hass).async_get_entity_id("button", DOMAIN, f"{dev.device_id}_battery_replaced")

    await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)
    await hass.async_block_till_done()

    v = view(entry, dev.device_id)
    assert v["replacement_count"] == 1
    assert v["replacements"][0]["source"] == "button"
    assert len(events) == 1 and events[0].data["device_id"] == dev.device_id
    sensor = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{dev.device_id}_battery_last_replaced")
    assert hass.states.get(sensor).state != "unknown"


async def test_naive_and_date_only_timestamps_are_local(hass, add_device, setup_integration) -> None:
    dev = add_device("Door")
    entry = await setup_integration()
    tz = ZoneInfo(hass.config.time_zone)

    await _record(hass, dev.device_id, "2026-01-10 10:00", note="first")
    await _record(hass, dev.device_id, "2026-03-01")  # date only -> noon local

    stamps = [r["ts"] for r in view(entry, dev.device_id)["replacements"]]
    assert stamps == [
        datetime(2026, 1, 10, 10, 0, tzinfo=tz).astimezone(UTC).isoformat(),
        datetime(2026, 3, 1, 12, 0, tzinfo=tz).astimezone(UTC).isoformat(),
    ]


async def test_average_and_prediction(hass, add_device, setup_integration) -> None:
    dev = add_device("Door")
    entry = await setup_integration()

    await _record(hass, dev.device_id, "2026-01-01T00:00:00+00:00")
    v = view(entry, dev.device_id)
    assert v["avg_interval_days"] is None and v["next_predicted"] is None  # needs 2

    await _record(hass, dev.device_id, "2026-03-02T00:00:00+00:00")  # +60 days
    await _record(hass, dev.device_id, "2026-04-01T00:00:00+00:00")  # +30 days, added out of order is fine
    v = view(entry, dev.device_id)
    assert v["avg_interval_days"] == 45.0
    assert dt_util.parse_datetime(v["next_predicted"]) == datetime(2026, 5, 16, tzinfo=UTC)
    assert v["last_replaced"] == "2026-04-01T00:00:00+00:00"


async def test_undo_and_delete(hass, add_device, setup_integration) -> None:
    dev = add_device("Door")
    entry = await setup_integration()
    await _record(hass, dev.device_id, "2026-01-01T00:00:00+00:00")
    await _record(hass, dev.device_id, "2026-02-01T00:00:00+00:00")

    await hass.services.async_call(DOMAIN, "undo_last", {"device_id": dev.device_id}, blocking=True)
    reps = view(entry, dev.device_id)["replacements"]
    assert [r["ts"][:10] for r in reps] == ["2026-01-01"]

    await hass.services.async_call(
        DOMAIN, "delete_replacement", {"device_id": dev.device_id, "replacement_id": reps[0]["id"]}, blocking=True
    )
    assert view(entry, dev.device_id)["replacements"] == []

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "undo_last", {"device_id": dev.device_id}, blocking=True)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "undo_last", {"device_id": "nope"}, blocking=True)


async def test_undo_removes_the_entry_just_recorded(hass, add_device, setup_integration) -> None:
    """The card's Undo deletes the recorded entry by ID, even with a future-dated one present."""
    dev = add_device("Door")
    entry = await setup_integration()
    future = (dt_util.utcnow() + timedelta(days=30)).isoformat()
    await _record(hass, dev.device_id, future, note="planned")

    res = await hass.services.async_call(
        DOMAIN, "record_replacement", {"device_id": dev.device_id}, blocking=True, return_response=True
    )
    await hass.services.async_call(
        DOMAIN, "delete_replacement",
        {"device_id": dev.device_id, "replacement_id": res["replacement"]["id"]}, blocking=True,
    )
    assert [r["note"] for r in view(entry, dev.device_id)["replacements"]] == ["planned"]


async def test_set_device_config_and_shopping_list(hass, add_device, setup_integration) -> None:
    low = add_device("Door", "percent", 3)
    entry = await setup_integration()
    await hass.services.async_call(
        DOMAIN, "set_device_config",
        {"device_id": low.device_id, "battery_type": "CR2032", "battery_qty": 2}, blocking=True,
    )
    await hass.async_block_till_done()
    state = hass.states.get("sensor.battery_log_shopping_list")
    assert state.state == "2"
    assert state.attributes["items"] == {"CR2032": 2}
    assert hass.states.get("sensor.battery_log_low").attributes["devices"][0]["name"] == "Door"


async def test_history_survives_immediate_reload(hass, hass_storage, add_device, setup_integration) -> None:
    """Regression: a change right before a reload (e.g. saving options) was lost,
    because the 2 s delayed save hadn't run yet."""
    dev = add_device("Door")
    entry = await setup_integration()
    await _record(hass, dev.device_id, "2026-01-01T00:00:00+00:00")

    assert await hass.config_entries.async_reload(entry.entry_id)  # no time passes
    await hass.async_block_till_done()
    assert view(entry, dev.device_id)["replacement_count"] == 1
