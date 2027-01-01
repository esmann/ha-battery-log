# Changelog

## Unreleased
- Fix: `battery_log.migrate_history` with the same device as source and target
  no longer erases that device's history; it is rejected.
- Fix: the card's *Undo* removes the battery change just recorded, not the
  newest one by date (which could be a future-dated entry).
- Fix: the starting level is read for the battery change it belongs to, also
  when the history holds a newer (e.g. future-dated) entry.
- Fix: changing the time of a battery change whose starting level is still
  being read moves the 24 h reading window with it (or ends it).
- The starting voltage (voltage sensors) can be typed in on the card and with
  the new `start_voltage` field of `record_replacement` / `update_replacement`.
  It is also in the `battery_log_replaced` event and in the new
  `last_start_voltage` attribute of the last-replaced sensor.
- New event `battery_log_replacement_updated` when a battery change is edited,
  with a `changed` list. Both events now also carry `replacement_id` and
  `start_level_source`.
- The brand list spells each brand as in its most recent battery change, so
  fixing a spelling takes effect right away.
- Fix: an ignored device no longer gets a Repairs offer to move history to it;
  an open offer is withdrawn when it is ignored and comes back when unignored.
- Fix: the card's device dialog updates its Ignore/Unignore button when the
  device is (un)ignored elsewhere while the dialog is open.

## 0.4.0 — 2027-01-01
- Ignore a device from the card's device dialog or with the new
  `battery_log.set_ignored` action. An ignored device stays tracked, but it is
  left out of the dead/low lists and sensors, the shopping list and Repairs. The
  card shows it only in an "Ignored" list at the bottom, where it can be
  unignored.

## 0.3.0 — 2027-01-01
- Battery changes record the battery **brand** and the **starting level** (the
  battery % right after the change). The card's Replaced button opens a short
  form with a list of brands used before. The starting level is read from the
  device automatically (highest reading up to 24 h after the change) unless
  typed in. Each change also keeps the battery type and quantity of that moment,
  ready for statistics per brand and type. Existing history is kept as it is.
- Edit a battery change from the card (✎) or with the new
  `battery_log.update_replacement` action.

## 0.2.0 — 2026-12-19
- Card: new "Unknown" list for batteries without a known level (the "?" icon):
  state unknown or missing, unavailable but not dead yet, or a voltage sensor
  without a voltage range. Toggle with `show_unknown`.
  A device can be in both Low and Unknown if its level is unknown but a
  separate low-battery sensor is on.

## 0.1.0 — first release
- Battery device discovery (%, voltage, low/OK), low and dead detection with grace period
- Permanent battery-change history with average interval and next-change prediction
- Battery type suggestions from the Battery Notes device library (MIT)
- Lovelace card (`custom:battery-log-card`) with a visual editor, loaded automatically
- Daily report blueprint, Repairs entries for dead devices, history migration (ZHA → Z2M)
- Full cleanup when the integration is deleted
- Icon with a dark-theme variant
- Automated tests against Home Assistant 2026.12.2
