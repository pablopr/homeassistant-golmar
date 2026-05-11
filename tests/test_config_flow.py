"""Tests for the Golmar config flow."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

from homeassistant import config_entries, data_entry_flow
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME

from custom_components.golmar.const import CONF_MONITOR_IP, DOMAIN
from custom_components.golmar.golmar_client import (
    GolmarAuthError,
    GolmarConnectionError,
)


async def test_user_step_success(hass, bypass_setup_fixture):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] == data_entry_flow.FlowResultType.FORM
    assert result["step_id"] == "user"

    with patch(
        "custom_components.golmar.config_flow.GolmarClient.validate_credentials",
        new=AsyncMock(return_value=None),
    ):
        result2 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_USERNAME: "user@example.com",
                CONF_PASSWORD: "secret",
                CONF_MONITOR_IP: "192.0.2.10",
            },
        )
        await hass.async_block_till_done()

    assert result2["type"] == data_entry_flow.FlowResultType.CREATE_ENTRY
    assert result2["data"][CONF_MONITOR_IP] == "192.0.2.10"
    assert result2["data"][CONF_USERNAME] == "user@example.com"


async def test_user_step_invalid_auth(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    with patch(
        "custom_components.golmar.config_flow.GolmarClient.validate_credentials",
        new=AsyncMock(side_effect=GolmarAuthError("bad creds")),
    ):
        result2 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_USERNAME: "user@example.com",
                CONF_PASSWORD: "wrong",
                CONF_MONITOR_IP: "192.0.2.10",
            },
        )
    assert result2["type"] == data_entry_flow.FlowResultType.FORM
    assert result2["errors"] == {"base": "invalid_auth"}


async def test_user_step_cannot_connect(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    with patch(
        "custom_components.golmar.config_flow.GolmarClient.validate_credentials",
        new=AsyncMock(side_effect=GolmarConnectionError("dns failed")),
    ):
        result2 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_USERNAME: "user@example.com",
                CONF_PASSWORD: "secret",
                CONF_MONITOR_IP: "192.0.2.10",
            },
        )
    assert result2["type"] == data_entry_flow.FlowResultType.FORM
    assert result2["errors"] == {"base": "cannot_connect"}
