# Battery Log for Home Assistant

<img src="custom_components/battery_log/brand/icon.png" alt="" width="96" align="right">

Keep track of every battery in your home:

- **Dead batteries**: devices whose battery entity has been unavailable for longer than a grace period (default 15 min)
- **Low batteries**: level at or below a threshold (default 5 %, adjustable per device)
- **Battery-change history** per device, with the average time between changes and a predicted next change
- **A "Battery replaced" button** per device, plus add-a-past-date, undo and delete
- **Battery type suggestions** (e.g. 2× CR2450) from the community
  [Battery Notes](https://github.com/andrew-codechimp/HA-Battery-Notes) device library
- **A dashboard card** with dead, low and unknown lists and a box per device (history on hover, details on click)
- **A daily report** blueprint: grouped by area, with a battery shopping list, sent to any notifier
- **Repairs entries** for dead devices, and **history migration** when a device is re-paired (e.g. ZHA → Zigbee2MQTT)

History is stored in Battery Log's own storage file, so recorder purges never
delete it.

Requires **Home Assistant 2026.12** or newer.

## Installation (Home Assistant Marketplace)

Home Assistant 2026.12 has a built-in **Marketplace** that replaces HACS. An
existing HACS install is taken over automatically.

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=esmann&repository=ha-battery-log&category=integration)

Or step by step:

1. Open **Settings → Marketplace** (an admin account is needed; it isn't listed
   under Devices & services).
2. **⋮ → Custom repositories**
   ([![Open Marketplace custom repositories.](https://my.home-assistant.io/badges/marketplace_repositories.svg)](https://my.home-assistant.io/redirect/marketplace_repositories/))
   and add `https://github.com/esmann/ha-battery-log` with type **Integration**.
   The first time, you're asked to **connect GitHub** (enter a code on github.com;
   it only reads public information) and to accept a warning about community code.
3. Open **Battery Log** in the Marketplace → **Install**
4. **Restart Home Assistant**
5. Add the integration:

   [![Open your Home Assistant instance and start setting up Battery Log.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=battery_log)

   or **Settings → Devices & services → Add integration → Battery Log**

Battery devices are discovered automatically: any device with a battery %,
battery voltage or battery-low entity.

### Manual installation (without the Marketplace)

Copy `custom_components/battery_log` into your `/config/custom_components/` and
restart Home Assistant.

## The dashboard card

The card is loaded automatically by the integration, so there's no resource to
add. Edit a dashboard → **Add card** → search **Battery Log**. All options are in
the visual editor; in YAML:

```yaml
type: custom:battery-log-card
title: Batteries
# show_dead: true
# show_low: true
# show_unknown: true   # batteries with the "?" icon (no level known)
# show_devices: true
# group_by_area: false
# sort: area   # area | name | level | last_replaced | next_predicted
# areas: [kitchen, hallway]   # area IDs (names work too)
```

A device can be listed under both **Low** and **Unknown**: when its level isn't
known but one of its separate low-battery sensors (on/off) is on.

It works best full-width: a view of type *Panel*, or a section spanning all
columns.

- **Replaced** on a box opens a short form: the battery **brand** (pick one you
  used before or type a new one; the brand you last used for that battery type
  is filled in), the **starting level** and a note. Then *Undo* is shown for 10 s.
- Leave the starting level empty and Battery Log reads it from the device: the
  highest level it reports from 15 min before the change to 24 h after. Devices
  that only report low/OK can't be read; type the level if you know it.
- Hover over **Changed** to see every change date, with brand and starting level.
- Click a box to see the full history, add a past date, edit (✎) or delete
  entries, and set the battery type, quantity, low threshold, dead grace period
  and voltage range.

Each change also keeps the battery type and quantity the device had at the
time, so the history can later give statistics per brand and battery type.

After updating the integration, hard-refresh the browser (Ctrl+Shift+R) if the
card looks outdated.

## Daily report (blueprint)

[![Open your Home Assistant instance and show the blueprint import dialog with this blueprint pre-filled.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fesmann%2Fha-battery-log%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fbattery_log%2Fdaily_report.yaml)

Then **Settings → Automations → Create automation → Battery Log – daily battery
report**. Choose the time and whether to create a persistent notification, and add
notify actions (mobile app, Telegram, e-mail…) using `{{ title }}` and `{{ message }}`:

```yaml
- action: notify.mobile_app_my_phone
  data:
    title: "{{ title }}"
    message: "{{ message }}"
```

Example message:

```
🔋 1 dead, 1 low
Hallway
  • Hallway motion — dead for 5 hours (2× CR2450)
Kitchen
  • Kitchen door — 4 % (1× CR1632)

Need: 2× CR2450, 1× CR1632
```

Nothing is sent when everything is fine (this can be turned off).

## Options

**Settings → Devices & services → Battery Log → Configure**

| Option | Default |
|---|---|
| Low battery threshold | 5 % |
| Dead after unavailable for | 15 min |
| Create a Repairs entry for each dead device | on |
| Suggest battery types from the Battery Notes library | on |
| Excluded devices | none |
| Exclude devices with this label | `battery_log_exclude` |

Per-device overrides are set in the card's device dialog or with
`battery_log.set_device_config`.

To stop hearing about a device without removing it, press **Ignore device** in
its dialog on the card (or call `battery_log.set_ignored`). An ignored device is
still tracked and keeps its history and its own entities, but it is left out of
the summary sensors, the shopping list and Repairs. The card shows it only in an
**Ignored** list at the bottom, with an **Unignore** button.

## Entities, events and actions

Per battery device (shown on the device's own page):

| Entity | |
|---|---|
| `button.<device>_battery_replaced` | records a battery change now |
| `sensor.<device>_battery_last_replaced` | timestamp; attributes `replacement_count`, `avg_interval_days`, `next_predicted`, `battery_type`, `battery_qty`, `battery_type_source`, `last_brand`, `last_start_level`, `last_start_voltage` |
| `binary_sensor.<device>_battery_low` | low battery |
| `binary_sensor.<device>_battery_dead` | dead (unavailable longer than the grace period) |

Summary sensors: `sensor.battery_log_dead`, `sensor.battery_log_low` and
`sensor.battery_log_shopping_list`. Their device lists are in the attributes.

Event `battery_log_replaced` (`device_id`, `replacement_id`, `ts`, `source`,
`note`, `brand`, `battery_type`, `start_level`, `start_voltage`,
`start_level_source`) when a change is recorded, and
`battery_log_replacement_updated` (the same fields, plus `changed`: the names of
the fields that changed) when one is edited. A starting level read from the
sensor later does not fire an event; it shows in `last_start_level`.

Actions: `battery_log.record_replacement` (optional past `timestamp`, `brand`,
`start_level`, `start_voltage`), `update_replacement` (change the time, brand,
battery type, starting level or voltage, or note of one entry), `delete_replacement`, `undo_last`,
`set_device_config`, `set_ignored` and `migrate_history`.

## Zigbee2MQTT and ZHA tips

- In Zigbee2MQTT, enable **availability** (Settings → Availability). Without it,
  Z2M never marks a dead device unavailable, so Battery Log can't detect it.
- When moving from ZHA to Zigbee2MQTT, Battery Log recognises each re-paired device
  by its Zigbee address and offers to move its history in **Settings → Repairs**.

## Uninstalling

1. Optional: back up `/config/.storage/battery_log` to keep the history.
2. **Settings → Devices & services → Battery Log → ⋮ → Delete.** This removes its
   entities, its Repairs entries and the history file. Your other devices are
   never modified.
3. Remove the Battery Log cards and the report automation.
4. When you delete it in step 2, Home Assistant asks **"Also uninstall Battery
   Log?"**: choose **Uninstall** and restart. (Or later: **Settings → Marketplace →
   Battery Log → Uninstall**.)

Delete the integration (step 2) before uninstalling the files; otherwise the
cleanup can't run.

Past entity states stay in the recorder database until it purges them. To remove
them sooner, use `recorder.purge_entities` with the exact entity IDs.

## Credits

Battery type suggestions use the **Battery Notes device library**, created and
maintained by [Andrew Jackson](https://github.com/andrew-codechimp) and the
[Battery Notes](https://github.com/andrew-codechimp/HA-Battery-Notes) community.
It is MIT licensed; the copyright notice is in
[`custom_components/battery_log/library/LICENSE`](custom_components/battery_log/library/LICENSE).
**Missing or wrong device? Please
[add it to Battery Notes](https://github.com/andrew-codechimp/HA-Battery-Notes/issues/new?template=new_device_request.yaml).**

## Development

Tests run against the real Home Assistant release in Docker; see
[tests/README.md](tests/README.md). GitHub runs them, plus hassfest and the HACS
checks, on every push.

## License

MIT — see [LICENSE](LICENSE).
