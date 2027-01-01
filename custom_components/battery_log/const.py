"""Constants for Battery Log."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "battery_log"
VERSION: Final = "0.4.0"

STORAGE_KEY: Final = DOMAIN
STORAGE_VERSION: Final = 1

# Options
CONF_LOW_THRESHOLD: Final = "low_threshold"
CONF_DEAD_GRACE: Final = "dead_grace_min"
CONF_REPAIRS: Final = "create_repairs"
CONF_EXCLUDE_DEVICES: Final = "exclude_devices"
CONF_EXCLUDE_LABEL: Final = "exclude_label"
CONF_USE_LIBRARY: Final = "use_battery_library"

DEFAULT_LOW_THRESHOLD: Final = 5
DEFAULT_DEAD_GRACE: Final = 15
DEFAULT_REPAIRS: Final = True
DEFAULT_EXCLUDE_LABEL: Final = "battery_log_exclude"
DEFAULT_USE_LIBRARY: Final = True

DEFAULT_OPTIONS: Final = {
    CONF_LOW_THRESHOLD: DEFAULT_LOW_THRESHOLD,
    CONF_DEAD_GRACE: DEFAULT_DEAD_GRACE,
    CONF_REPAIRS: DEFAULT_REPAIRS,
    CONF_EXCLUDE_DEVICES: [],
    CONF_EXCLUDE_LABEL: DEFAULT_EXCLUDE_LABEL,
    CONF_USE_LIBRARY: DEFAULT_USE_LIBRARY,
}

# Per-device config keys (stored in .storage/battery_log)
DEVICE_CONFIG_KEYS: Final = (
    "low_threshold",
    "dead_grace_min",
    "battery_type",
    "battery_qty",
    "voltage_min",
    "voltage_max",
    "primary_entity",
)

KIND_PERCENT: Final = "percent"
KIND_VOLTAGE: Final = "voltage"
KIND_BINARY: Final = "binary"

SOURCE_BUTTON: Final = "button"
SOURCE_MANUAL: Final = "manual"
SOURCE_MIGRATED: Final = "migrated"

# Starting level of a new battery: read from the sensor automatically. The highest
# reading between START_LOOKBACK before the change and START_WINDOW after it counts
# (some devices first report a stale or settling value). A value typed in wins.
START_WINDOW: Final = timedelta(hours=24)
START_LOOKBACK: Final = timedelta(minutes=15)
START_AUTO: Final = "auto"
START_MANUAL: Final = "manual"

EVENT_REPLACED: Final = f"{DOMAIN}_replaced"
EVENT_REPLACEMENT_UPDATED: Final = f"{DOMAIN}_replacement_updated"

SIGNAL_UPDATE: Final = f"{DOMAIN}_update"  # global: any change
SIGNAL_NEW_DEVICE: Final = f"{DOMAIN}_new_device"
SIGNAL_REMOVED_DEVICE: Final = f"{DOMAIN}_removed_device"

FRONTEND_URL: Final = f"/{DOMAIN}_static"
CARD_FILENAME: Final = "battery-log-card.js"

NO_AREA: Final = "No area"


def signal_device(device_id: str) -> str:
    """Dispatcher signal for a single device."""
    return f"{DOMAIN}_update_{device_id}"
