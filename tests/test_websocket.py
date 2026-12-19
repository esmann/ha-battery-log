"""WebSocket API used by the card."""

from homeassistant.core import HomeAssistant

from custom_components.battery_log.const import DOMAIN


async def test_devices_and_subscribe(hass: HomeAssistant, hass_ws_client, add_device, setup_integration) -> None:
    dev = add_device("Door", "percent", 3, manufacturer="IKEA of Sweden", model="Remote Control N2")
    await setup_integration()
    client = await hass_ws_client(hass)

    await client.send_json_auto_id({"type": f"{DOMAIN}/devices"})
    msg = await client.receive_json()
    assert msg["success"]
    result = msg["result"]
    assert [d["device_id"] for d in result["devices"]] == [dev.device_id]
    assert result["options"]["low_threshold"] == 5
    assert result["library"]["credit"].startswith("Battery Notes")

    await client.send_json_auto_id({"type": f"{DOMAIN}/subscribe"})
    assert (await client.receive_json())["success"]
    first = await client.receive_json()
    assert first["type"] == "event" and first["event"]["devices"][0]["low"] is True

    await hass.services.async_call(DOMAIN, "record_replacement", {"device_id": dev.device_id}, blocking=True)
    pushed = await client.receive_json()
    assert pushed["event"]["devices"][0]["replacement_count"] == 1
