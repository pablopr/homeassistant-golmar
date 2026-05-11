"""Unit tests for the Golmar protocol client (no network)."""

from __future__ import annotations

import asyncio
import time
from unittest.mock import AsyncMock, patch

import aiohttp
import pytest

from custom_components.golmar.golmar_client import (
    GolmarClient,
    GolmarError,
    GolmarRateLimitError,
    _build_cloud_envelope,
    _build_device_opendoor_envelope,
    _extract_error,
    _extract_first_oac,
    _extract_session_id,
)


# -- Pure helpers -----------------------------------------------------------


def test_envelope_session_id_extraction():
    body = (
        b'<?xml version="1.0"?>'
        b"<envelope><header><session><id>ABCDEF</id><timeout>0</timeout></session>"
        b"<result>0</result></header></envelope>"
    )
    assert _extract_session_id(body) == "ABCDEF"


def test_envelope_session_id_missing():
    assert _extract_session_id(b"") is None
    assert _extract_session_id(b"<garbage/>") is None


def test_envelope_first_oac_extraction():
    body = (
        b"<envelope><header/><content><device>"
        b"<id>tdks123</id><out-auth-code>abcdef0123</out-auth-code>"
        b"</device></content></envelope>"
    )
    assert _extract_first_oac(body) == "abcdef0123"


def test_envelope_first_oac_no_device():
    body = b"<envelope><content/></envelope>"
    assert _extract_first_oac(body) is None


def test_envelope_error_extraction():
    body = b"<envelope><body><error>401</error></body></envelope>"
    assert _extract_error(body) == "401"


def test_envelope_error_unknown():
    assert _extract_error(b"non-xml") == "?"


def test_build_cloud_envelope_includes_oem_constants():
    body = _build_cloud_envelope(
        "login", seq=1, sid="", content_xml="<content/>", client_id="003-4053-x"
    )
    assert b"<flag>tdkcloud</flag>" in body
    assert b"<version>v1.13</version>" in body
    assert b"<oem>G0053,A0053</oem>" in body
    assert b"<app>4053</app>" in body
    assert b"<type>3</type>" in body


def test_build_device_opendoor_envelope_shape():
    oac = "f" * 64
    env = _build_device_opendoor_envelope(oac)
    assert "<username>adminapp2</username>" in env
    assert "<passwordencode>1</passwordencode>" in env
    assert "<security>username</security>" in env
    assert "<command>set.device.opendoor</command>" in env
    assert "<locknumber>1</locknumber>" in env
    # OAC appears both in the header and in the inner content.
    assert env.count(f"<password>{oac}</password>") == 2


# -- Client behaviour ------------------------------------------------------


def _make_client(session, **overrides) -> GolmarClient:
    defaults = dict(
        cloud_host="cloud.test",
        monitor_ip="192.0.2.10",  # TEST-NET-1
        username="u",
        password="p",
        oac_cache_ttl_s=300,
        max_unlocks_per_hour=10,
        min_seconds_between_unlocks=5,
        request_timeout_s=2.0,
        monitor_retry_delay_s=0.01,
    )
    defaults.update(overrides)
    return GolmarClient(session, **defaults)


@pytest.fixture
async def session():
    async with aiohttp.ClientSession() as s:
        yield s


async def test_rate_limit_min_seconds_between(session):
    client = _make_client(session, min_seconds_between_unlocks=10)
    client._unlock_history.append(time.monotonic())
    with pytest.raises(GolmarRateLimitError):
        client._enforce_rate_limit()


async def test_rate_limit_hourly_cap(session):
    client = _make_client(
        session, max_unlocks_per_hour=3, min_seconds_between_unlocks=0
    )
    now = time.monotonic()
    for _ in range(3):
        client._unlock_history.append(now - 600)  # 10 min ago, within hour
    with pytest.raises(GolmarRateLimitError):
        client._enforce_rate_limit()


async def test_oac_cache_reuses_within_ttl(session):
    client = _make_client(session, oac_cache_ttl_s=300)
    fetched = {"n": 0}

    async def fake_fetch():
        fetched["n"] += 1
        return "deadbeef" * 8

    with patch.object(client, "_fetch_oac_from_cloud", new=AsyncMock(side_effect=fake_fetch)):
        oac1 = await client._get_oac()
        oac2 = await client._get_oac()
    assert oac1 == oac2
    assert fetched["n"] == 1


async def test_send_opendoor_clears_oac_cache_on_401(session):
    client = _make_client(session)
    client._oac = "stale-oac"
    client._oac_obtained_at = time.monotonic()

    async def fake_post(url, body):
        return "401"

    with patch.object(client, "_post_opendoor", new=AsyncMock(side_effect=fake_post)):
        with pytest.raises(GolmarError):
            await client._send_opendoor("stale-oac")
    assert client._oac is None


async def test_send_opendoor_retries_on_connection_refused(session):
    client = _make_client(session, monitor_retry_delay_s=0.0)
    calls = {"n": 0}

    async def fake_post(url, body):
        calls["n"] += 1
        if calls["n"] == 1:
            raise aiohttp.ClientConnectorError(
                connection_key=None,  # type: ignore[arg-type]
                os_error=OSError("refused"),
            )
        return "0"

    with patch.object(client, "_post_opendoor", new=AsyncMock(side_effect=fake_post)):
        await client._send_opendoor("f" * 64)
    assert calls["n"] == 2


async def test_concurrent_open_gate_calls_are_serialized(session):
    client = _make_client(session, min_seconds_between_unlocks=0)
    timeline: list[str] = []

    async def fake_get_oac():
        return "a" * 64

    async def fake_send(oac):
        timeline.append("start")
        await asyncio.sleep(0.05)
        timeline.append("end")

    with (
        patch.object(client, "_get_oac", new=AsyncMock(side_effect=fake_get_oac)),
        patch.object(client, "_send_opendoor", new=AsyncMock(side_effect=fake_send)),
    ):
        await asyncio.gather(
            client.open_gate(reason="a"),
            client.open_gate(reason="b"),
        )
    assert timeline == ["start", "end", "start", "end"]


async def test_open_gate_full_flow(session, caplog):
    """End-to-end open_gate with cloud + device interactions stubbed."""
    import logging

    client = _make_client(session)
    captured: dict = {}

    async def fake_get_oac():
        return "a" * 64

    async def fake_send(oac):
        captured["oac"] = oac

    with (
        patch.object(client, "_get_oac", new=AsyncMock(side_effect=fake_get_oac)),
        patch.object(client, "_send_opendoor", new=AsyncMock(side_effect=fake_send)),
        caplog.at_level(logging.INFO, logger="custom_components.golmar.golmar_client"),
    ):
        await client.open_gate(reason="unit-test")

    assert captured["oac"] == "a" * 64
    assert len(client._unlock_history) == 1
    assert any("golmar.unlock ok" in r.message for r in caplog.records)
    assert any("unit-test" in r.message for r in caplog.records)
