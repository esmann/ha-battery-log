"""Serve the bundled Lovelace card and load it on every dashboard."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant

from .const import CARD_FILENAME, FRONTEND_URL, VERSION


async def async_register_frontend(hass: HomeAssistant) -> None:
    www = Path(__file__).parent / "www"
    await hass.http.async_register_static_paths(
        [StaticPathConfig(FRONTEND_URL, str(www), cache_headers=False)]
    )
    mtime = int((www / CARD_FILENAME).stat().st_mtime) if (www / CARD_FILENAME).exists() else 0
    add_extra_js_url(hass, f"{FRONTEND_URL}/{CARD_FILENAME}?v={VERSION}-{mtime}")
