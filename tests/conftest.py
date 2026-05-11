"""Shared pytest fixtures for the Golmar integration tests."""

from __future__ import annotations

from collections.abc import Generator
from unittest.mock import patch

import pytest


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(
    enable_custom_integrations,
) -> Generator[None, None, None]:
    """Enable loading custom integrations in all tests."""
    yield


@pytest.fixture
def bypass_setup_fixture() -> Generator[None, None, None]:
    """Prevent setup of the integration during config_flow tests."""
    with patch(
        "custom_components.golmar.async_setup_entry",
        return_value=True,
    ):
        yield
