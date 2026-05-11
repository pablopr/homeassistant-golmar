"""Tests for the Golmar Open Gate button entity."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.golmar.const import CONF_MONITOR_IP, DOMAIN
from custom_components.golmar.golmar_client import GolmarRateLimitError


async def _setup_entry(hass) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_USERNAME: "user@example.com",
            CONF_PASSWORD: "secret",
            CONF_MONITOR_IP: "192.0.2.10",
        },
        unique_id="cloud.test::192.0.2.10",
        title="Golmar (192.0.2.10)",
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_button_press_calls_open_gate(hass):
    entry = await _setup_entry(hass)
    client = hass.data[DOMAIN][entry.entry_id]
    open_gate = AsyncMock(return_value=None)
    with patch.object(client, "open_gate", open_gate):
        await hass.services.async_call(
            "button",
            "press",
            {"entity_id": "button.golmar_192_0_2_10_open_gate"},
            blocking=True,
        )
    open_gate.assert_awaited_once()


async def test_button_press_rate_limit_surfaces_error(hass):
    entry = await _setup_entry(hass)
    client = hass.data[DOMAIN][entry.entry_id]
    with patch.object(
        client,
        "open_gate",
        new=AsyncMock(side_effect=GolmarRateLimitError("too soon")),
    ):
        with pytest.raises(HomeAssistantError):
            await hass.services.async_call(
                "button",
                "press",
                {"entity_id": "button.golmar_192_0_2_10_open_gate"},
                blocking=True,
            )
