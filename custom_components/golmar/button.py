"""Button entity for the Golmar Intercom integration."""

from __future__ import annotations

import logging

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_MONITOR_IP, DOMAIN, MANUFACTURER, MODEL
from .golmar_client import GolmarClient, GolmarError, GolmarRateLimitError

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Golmar button entities."""
    client: GolmarClient = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([GolmarOpenGateButton(entry, client)])


class GolmarOpenGateButton(ButtonEntity):
    """A button that triggers a one-shot gate unlock."""

    _attr_has_entity_name = True
    _attr_name = "Open Gate"
    _attr_icon = "mdi:gate-open"

    def __init__(self, entry: ConfigEntry, client: GolmarClient) -> None:
        self._client = client
        monitor_ip = entry.data[CONF_MONITOR_IP]
        self._attr_unique_id = f"{entry.entry_id}_open_gate"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, monitor_ip)},
            manufacturer=MANUFACTURER,
            model=MODEL,
            name=entry.title,
            configuration_url=f"http://{monitor_ip}",
        )

    async def async_press(self) -> None:
        """Handle the button press."""
        try:
            await self._client.open_gate(reason="ha_button")
        except GolmarRateLimitError as e:
            _LOGGER.warning("Golmar unlock rate-limited: %s", e)
            raise HomeAssistantError(f"Rate limited: {e}") from e
        except GolmarError as e:
            _LOGGER.error("Golmar unlock failed: %s", e)
            raise HomeAssistantError(str(e)) from e
