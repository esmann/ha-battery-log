# Changelog

## Unreleased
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
