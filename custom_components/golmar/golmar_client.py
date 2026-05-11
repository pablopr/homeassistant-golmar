"""Golmar G2Call+ protocol client (aiohttp).

Reverse-engineered protocol — see docs/PROTOCOL.md.

Flow:
  1. POST https://{cloud_host}/auth/user;jus_duplex=down  (bootstrap)
  2. POST .../jus_duplex=up   with a login envelope; the response arrives
     on a freshly reopened /down long-poll stream. SHA-256-hex the password.
  3. Reopen /down and POST a `get-device-list` envelope. Extract
     <out-auth-code> for the configured monitor.
  4. POST http://{monitor_ip}/tdkcgi  with a set.device.opendoor envelope.

The out-auth-code is cached for `oac_cache_ttl_s` to avoid hitting the
cloud on every press.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import ssl
import time
import uuid
import xml.etree.ElementTree as ET
from collections import deque
from pathlib import Path

import aiohttp

_LOGGER = logging.getLogger(__name__)

# Hard-coded protocol constants discovered by reverse-engineering G2Call+ V3.1.
# OEM constants — do not change per-user.
_FLAG = "tdkcloud"
_VERSION = "v1.13"           # BuildConfig.AUTH_CODE=2 → "v1.13"
_OEM_ID = "G0053,A0053"      # AppConfig.OEM_ID for Golmar OEM
_APP_ID = "4053"
_CLIENT_TYPE = 3
_LAN_USERNAME = "adminapp2"  # SDKConst.DEVICE_USER_NAME
_LAN_SECURITY = "username"
_LAN_PASSWORDENCODE = "1"

# Self-signed TLS cert (O=QUALVISION) used by the cloud. Bundled at
# certs/qualvision.pem next to this module.
_CERT_PATH = Path(__file__).parent / "certs" / "qualvision.pem"


class GolmarError(Exception):
    """Top-level client error."""


class GolmarAuthError(GolmarError):
    """Cloud login or device-list auth failed."""


class GolmarConnectionError(GolmarError):
    """Could not reach the cloud or the monitor."""


class GolmarRateLimitError(GolmarError):
    """Local rate limiter rejected the request."""


class GolmarClient:
    """Pure protocol client for Golmar G2Call+ — cloud OAC + LAN unlock."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        *,
        cloud_host: str,
        monitor_ip: str,
        username: str,
        password: str,
        oac_cache_ttl_s: int = 300,
        max_unlocks_per_hour: int = 10,
        min_seconds_between_unlocks: int = 5,
        request_timeout_s: float = 10.0,
        monitor_retry_delay_s: float = 8.0,
    ) -> None:
        self._session = session
        self._cloud_host = cloud_host
        self._monitor_ip = monitor_ip
        self._username = username
        self._password = password
        self._oac_cache_ttl_s = oac_cache_ttl_s
        self._max_unlocks_per_hour = max_unlocks_per_hour
        self._min_seconds_between_unlocks = min_seconds_between_unlocks
        self._request_timeout_s = request_timeout_s
        self._monitor_retry_delay_s = monitor_retry_delay_s
        self._oac: str | None = None
        self._oac_obtained_at: float = 0.0
        self._unlock_history: deque[float] = deque(maxlen=128)
        self._lock = asyncio.Lock()

    # -- Public API ----------------------------------------------------------
    async def open_gate(self, reason: str | None = None) -> None:
        """Open the main gate. Raises on failure.

        `reason` is included in the log for audit. The gate auto-closes in
        3-5 seconds; there is no close command.
        """
        async with self._lock:
            self._enforce_rate_limit()
            oac = await self._get_oac()
            await self._send_opendoor(oac)
            self._unlock_history.append(time.monotonic())
        _LOGGER.info(
            "golmar.unlock ok (monitor=%s, reason=%s)",
            self._monitor_ip,
            reason or "-",
        )

    async def validate_credentials(self) -> None:
        """Run cloud login + device-list to confirm creds are usable.

        Does NOT issue an unlock. Used by the HA config flow to validate
        user input. Raises GolmarAuthError or GolmarConnectionError.
        """
        await self._fetch_oac_from_cloud()

    # -- Internals -----------------------------------------------------------
    def _enforce_rate_limit(self) -> None:
        now = time.monotonic()
        if self._unlock_history:
            since_last = now - self._unlock_history[-1]
            if since_last < self._min_seconds_between_unlocks:
                raise GolmarRateLimitError(
                    f"only {since_last:.1f}s since last unlock "
                    f"(min {self._min_seconds_between_unlocks}s)"
                )
        window_start = now - 3600
        recent = sum(1 for t in self._unlock_history if t >= window_start)
        if recent >= self._max_unlocks_per_hour:
            raise GolmarRateLimitError(
                f"{recent} unlocks in last hour "
                f"(limit {self._max_unlocks_per_hour})"
            )

    async def _get_oac(self) -> str:
        now = time.monotonic()
        fresh = (
            self._oac is not None
            and (now - self._oac_obtained_at) < self._oac_cache_ttl_s
        )
        if fresh:
            assert self._oac is not None
            return self._oac
        oac = await self._fetch_oac_from_cloud()
        self._oac = oac
        self._oac_obtained_at = now
        return oac

    def _ssl_context(self) -> ssl.SSLContext:
        # The Qualvision server uses a self-signed cert (O=QUALVISION, no
        # SAN, validity year 2000) that the G2Call+ SDK trusts
        # unconditionally. We replicate the SDK's posture: do not verify
        # the cert chain or the hostname. TLS encryption itself stays
        # active — only the verification step is skipped.
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx

    async def _fetch_oac_from_cloud(self) -> str:
        client_id = f"003-{_APP_ID}-{uuid.uuid4().hex[:16]}"
        # ssl.create_default_context() reads cert bundles from disk, which blocks.
        # HA flags this in the event loop, so push it to a worker thread.
        ctx = await asyncio.to_thread(self._ssl_context)
        base = f"https://{self._cloud_host}"

        # Use a fresh aiohttp session per OAC fetch. Sharing HA's session leaks
        # stale cookies and keep-alive connections to the Qualvision server,
        # which makes the bootstrap /down POST hang until timeout.
        outer_session = self._session
        try:
            self._session = aiohttp.ClientSession()
            try:
                # Bootstrap cookie
                await self._cloud_post(
                    f"{base}/auth/user;jus_duplex=down",
                    body=b"",
                    ssl=ctx,
                )
                sid = await self._login_and_get_session(base, client_id, ctx)
                return await self._get_devicelist_oac(base, client_id, sid, ctx)
            finally:
                await self._session.close()
                self._session = outer_session
        except aiohttp.ClientConnectorError as e:
            _LOGGER.exception("Golmar cloud unreachable")
            raise GolmarConnectionError(f"cloud unreachable: {e}") from e
        except asyncio.TimeoutError as e:
            _LOGGER.exception("Golmar cloud request timed out")
            raise GolmarConnectionError("cloud request timed out") from e

    async def _cloud_post(
        self,
        url: str,
        *,
        body: bytes,
        ssl: ssl.SSLContext,
        timeout: float | None = None,
    ) -> None:
        t = aiohttp.ClientTimeout(total=timeout or self._request_timeout_s)
        async with self._session.post(
            url,
            data=body,
            headers={"Content-Type": "application/xml;charset=utf-8"},
            ssl=ssl,
            timeout=t,
        ) as resp:
            await resp.read()

    async def _down_collect(
        self,
        url: str,
        *,
        ssl: ssl.SSLContext,
        sentinel: bytes | None = None,
        timeout: float = 12.0,
    ) -> bytes:
        """Open the /down long-poll and collect chunks until envelope closes."""
        chunks: list[bytes] = []
        t = aiohttp.ClientTimeout(total=timeout)
        async with self._session.post(
            url,
            data=b"",
            headers={"Content-Type": "application/xml;charset=utf-8"},
            ssl=ssl,
            timeout=t,
        ) as resp:
            async for c in resp.content.iter_chunked(4096):
                if not c:
                    continue
                chunks.append(c)
                joined = b"".join(chunks)
                if b"</envelope>" in joined and (
                    sentinel is None or sentinel in joined
                ):
                    break
        return b"".join(chunks)

    async def _login_and_get_session(
        self, base: str, client_id: str, ctx: ssl.SSLContext
    ) -> str:
        p_sha = hashlib.sha256(self._password.encode("utf-8")).hexdigest()
        login_content = (
            f"<content><account>{self._username}</account>"
            f"<password>{p_sha}</password>"
            "<auth-type>0</auth-type><auth-code></auth-code>"
            "<ip-region-id>0</ip-region-id></content>"
        )
        body = _build_cloud_envelope(
            "login", seq=1, sid="", content_xml=login_content, client_id=client_id
        )
        async with asyncio.TaskGroup() as tg:
            down_task = tg.create_task(
                self._down_collect(
                    f"{base}/auth/user;jus_duplex=down", ssl=ctx, timeout=12.0
                )
            )
            await asyncio.sleep(0.4)  # let /down attach before /up
            await self._cloud_post(
                f"{base}/auth/user;jus_duplex=up",
                body=body,
                ssl=ctx,
                timeout=8.0,
            )
        raw = down_task.result()
        if not raw:
            raise GolmarConnectionError(
                "cloud login: /down returned no bytes (timeout?)"
            )
        sid = _extract_session_id(raw)
        if not sid:
            raise GolmarAuthError("cloud login: no session id in response")
        return sid

    async def _get_devicelist_oac(
        self, base: str, client_id: str, sid: str, ctx: ssl.SSLContext
    ) -> str:
        body = _build_cloud_envelope(
            "get-device-list",
            seq=2,
            sid=sid,
            content_xml=(
                "<content><filter></filter><order>0</order>"
                "<count>0</count><page>0</page><owner></owner></content>"
            ),
            client_id=client_id,
        )
        async with asyncio.TaskGroup() as tg:
            down_task = tg.create_task(
                self._down_collect(
                    f"{base}/auth/user;jus_duplex=down",
                    ssl=ctx,
                    sentinel=b"get-device-list",
                    timeout=12.0,
                )
            )
            await asyncio.sleep(0.4)
            await self._cloud_post(
                f"{base}/auth/user;jus_duplex=up",
                body=body,
                ssl=ctx,
                timeout=8.0,
            )
        raw = down_task.result()
        if not raw:
            raise GolmarConnectionError(
                "cloud get-device-list: /down returned no bytes"
            )
        oac = _extract_first_oac(raw)
        if not oac:
            raise GolmarAuthError("cloud get-device-list: no out-auth-code")
        return oac

    async def _send_opendoor(self, oac: str) -> None:
        url = f"http://{self._monitor_ip}/tdkcgi"
        body = _build_device_opendoor_envelope(oac)
        try:
            err = await self._post_opendoor(url, body)
        except aiohttp.ClientConnectorError:
            _LOGGER.warning(
                "golmar.unlock connection refused; sleeping %.1fs and retrying once",
                self._monitor_retry_delay_s,
            )
            await asyncio.sleep(self._monitor_retry_delay_s)
            try:
                err = await self._post_opendoor(url, body)
            except aiohttp.ClientConnectorError as e:
                raise GolmarConnectionError(
                    f"monitor unreachable at {self._monitor_ip}: {e}"
                ) from e
        if err != "0":
            if err == "401":
                # Invalidate cached OAC so the next call refreshes from the cloud.
                # Safe to mutate here: open_gate() holds self._lock.
                self._oac = None
            raise GolmarError(f"monitor returned error={err}")

    async def _post_opendoor(self, url: str, body: str) -> str:
        """POST opendoor envelope; return <error> code as string."""
        t = aiohttp.ClientTimeout(total=self._request_timeout_s)
        async with self._session.post(
            url,
            data=body.encode("utf-8"),
            headers={"Content-Type": "application/xml;charset=utf-8"},
            timeout=t,
        ) as resp:
            if resp.status != 200:
                raise GolmarError(f"monitor HTTP status {resp.status}")
            content = await resp.read()
        return _extract_error(content)


# -- Pure helpers (testable in isolation) ------------------------------------


def _build_cloud_envelope(
    command: str, seq: int, sid: str, content_xml: str, client_id: str
) -> bytes:
    env = ET.Element("envelope")
    h = ET.SubElement(env, "header")
    for k, v in (
        ("flag", _FLAG),
        ("version", _VERSION),
        ("command", command),
        ("seq", str(seq)),
        ("session", sid or ""),
        ("user-data", ""),
    ):
        ET.SubElement(h, k).text = v
    cl = ET.SubElement(h, "client")
    for k, v in (
        ("id", client_id),
        ("type", str(_CLIENT_TYPE)),
        ("oem", _OEM_ID),
        ("app", _APP_ID),
    ):
        ET.SubElement(cl, k).text = v
    raw = ET.tostring(env, encoding="utf-8")
    raw = raw.replace(b"</envelope>", content_xml.encode("utf-8") + b"</envelope>")
    return b'<?xml version="1.0" encoding="UTF-8"?>' + raw


def _build_device_opendoor_envelope(oac: str) -> str:
    # DeviceUnlockContent variant (verified working against ART 7W/G2+).
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<envelope>"
        "<header>"
        f"<password>{oac}</password>"
        f"<passwordencode>{_LAN_PASSWORDENCODE}</passwordencode>"
        f"<security>{_LAN_SECURITY}</security>"
        f"<username>{_LAN_USERNAME}</username>"
        "</header>"
        "<body>"
        "<command>set.device.opendoor</command>"
        "<content>"
        "<door>1</door><locknumber>1</locknumber>"
        f"<password>{oac}</password>"
        "</content>"
        "</body>"
        "</envelope>"
    )


def _extract_session_id(buf: bytes) -> str | None:
    if not buf:
        return None
    env = _find_envelope(buf)
    if env is None:
        return None
    return env.findtext(".//session/id")


def _extract_first_oac(buf: bytes) -> str | None:
    if not buf:
        return None
    env = _find_envelope(buf)
    if env is None:
        return None
    dev = env.find(".//device")
    if dev is None:
        return None
    return dev.findtext("out-auth-code")


def _extract_error(content: bytes) -> str:
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        return "?"
    el = root.find(".//error")
    return (el.text or "?") if el is not None else "?"


def _find_envelope(buf: bytes) -> ET.Element | None:
    idx = buf.find(b"<envelope")
    if idx < 0:
        return None
    end = buf.find(b"</envelope>", idx)
    if end < 0:
        return None
    try:
        return ET.fromstring(buf[idx : end + len(b"</envelope>")])
    except ET.ParseError:
        return None
