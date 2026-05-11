# Golmar ART 7W/G2+ — protocol notes

End-to-end protocol summary for talking to the Golmar ART 7W/G2+ video
intercom from Python, validated against firmware in 2026-05.

## Architecture

```
┌─────────────────┐                    ┌───────────────────────┐
│  Python client  │ ── HTTPS (cloud)──▶│ golmar.qvcloud.net    │
│ (this repo)     │                    │  · login              │
│                 │                    │  · get-device-list    │
│                 │                    │    → out-auth-code    │
└────────┬────────┘                    └───────────────────────┘
         │
         │  HTTP (LAN, /tdkcgi)
         ▼
┌─────────────────┐
│ Monitor LAN IP  │  e.g. 192.168.86.20
│ Qualvision OEM  │
│ "adminapp2"     │
└─────────────────┘
```

## Cloud layer (golmar.qvcloud.net, port 443, self-signed TLS)

- Self-signed cert: `O=QUALVISION`, no SAN — **pin cert, skip
  hostname verification** (same as the app does).
- Duplex over two HTTP endpoints:
  - `POST /auth/user;jus_duplex=down` — long-poll, server→client
    response channel. Open it BEFORE any command and keep it open.
  - `POST /auth/user;jus_duplex=up` — client→server commands.
    The /up response body is always empty; the actual reply arrives
    over the /down stream.
- After login, **reopen** the /down stream (the server binds
  per-session response delivery to a freshly opened /down).
- Each request body is an XML envelope:
  - Header has: `flag=tdkcloud`, `version=v1.13` (because
    `BuildConfig.AUTH_CODE=2` selects v1.13), `command`, `seq`,
    `session`, `user-data`, and a `<client>` block with
    `id=003-4053-{random_hex}`, `type=3`, `oem=G0053,A0053`,
    `app=4053`.
  - Content varies per command.
- Login content:
  - `account` = the user's G2Call+ email (case-sensitive)
  - `password` = **`sha256(plaintext_password).hex().lower()`** — 64
    hex chars. The `length != 64` guard in `QvApi.userLogin:514`
    prevents double-hashing.
  - `auth-type=0`, `auth-code=""`, `ip-region-id=0`.
- Login response contains `<session><id>...</id></session>` (84 chars).
  Use this id as the `<session>` string in subsequent envelopes.
- `get-device-list` content needs `<filter></filter>`, `<order>0</order>`,
  `<count>0</count>`, `<page>0</page>`, `<owner></owner>`.
  Response includes per-device: `id` (umid), `model`, `type`,
  `out-auth-code` (64-hex SHA-256 of admin password), `dynamic-password`
  (152-base64), `data-encode-key` (32 chars), `password-expired`,
  `default-out-auth-code`, `is-default-out-authcode`, etc.

## Device LAN layer (`http://<monitor-ip>/tdkcgi`)

- Plain HTTP on port 80 works. HTTPS on 443 also works but uses the
  same self-signed cert as the cloud. Either is fine.
- **No HTTP Digest auth** — all authentication lives inside the XML
  envelope header. The `WWW-Authenticate` machinery in the APK is
  for an alternate firmware variant.
- Envelope shape for LAN commands:

  ```xml
  <envelope>
    <header>
      <password>{out-auth-code}</password>
      <passwordencode>1</passwordencode>
      <security>username</security>
      <username>adminapp2</username>
    </header>
    <body>
      <command>{command-name}</command>
      <content>...</content>
    </body>
  </envelope>
  ```

  Important details:
  - `username=adminapp2` — this is `SDKConst.DEVICE_USER_NAME`. The
    other constant `CGI_DEVICE_USERNAME="adminapp"` is for a different
    auth path that requires the native `sslAes256EncryptForAuthVSU`
    (`libqv-p2p-v2.so`). We don't need that path.
  - `<password>` in the header is the `out-auth-code` returned by the
    cloud `get-device-list`. It's already 64-hex SHA-256 so
    `EncodeDevicePassword` passes it unchanged.
  - `<passwordencode>1</passwordencode>` is required for this path.

- Confirmed working commands (read-only):
  - `get.system.upgradeprocess` → `<process>0</process>`
  - `get.device.qrcode` → JSON with umid, mac, factory pin, model
  - `get.encode.fps` → fpsmode
- Confirmed working unlock command:
  - `set.device.opendoor` with content
    `<door>1</door><locknumber>1</locknumber><password>{out-auth-code}</password>`
    → `<error>0</error>` → gate physically opens.
- Failure / curiosity codes seen:
  - `<error>-1</error>` → command name not recognized OR envelope shape
    wrong (OpenLockContent without `<locknumber>` is rejected).
  - `<error>-3</error>` → unlock-PIN candidate is incorrect (from
    `set.opendoor.checkpassword`).
  - `<error>401</error>` → header auth invalid.
  - (Note: HTTP status is always 200; the `<error>` is the real result.)

## No close-door API

The monitor only emits an unlock pulse. The gate closes on its own
via spring/gravity in 3-5 seconds. There is no `set.device.closedoor`
or equivalent in the SDK.

## Device awake/asleep — RESOLVED (2026-05-11)

The monitor's HTTP ports (80/443) are observably **not always open**:
they close briefly when the device is idle. **The official Android app
is NOT required** to keep them open. Confirmed empirically:

1. User force-closed G2Call+ on the phone (Force Stop, not just
   background).
2. Waited a long time (user reports "hours") without touching the app.
3. Ran `poc/golmar_opendoor.py` from Python — gate physically opened.

The monitor maintains its own cloud (MQTT/P2P) keepalive independent of
any mobile client. The HTTP ports may still close during deep idle
periods, but they reopen on activity (including our own cloud login,
which apparently triggers a wake-up via the device's own cloud link).

Practical consequence: the EMS adapter does NOT need to keep an Android
client running. The user can keep the official app installed only for
push notifications and configuration; opendoor is fully autonomous.
The adapter should still treat "connection refused on /tdkcgi" as a
recoverable error — retry after, say, 10s — because the device may
need a moment to wake.

## Where this came from

- APK G2Call+ V3.1 build 28, package `es.golmar.g2callplus`,
  base.apk SHA-256 `9cd8fee6...`.
- Decompiled with apktool 3.0.2 + jadx 1.5.5.
- Code paths followed:
  - Cloud password hash: `QvApi.userLogin:514`
  - Cloud envelope header constants: `SDKVariates` + `QvCore`
  - LAN auth shape: `DeviceRequestHelp.initHeader` (LAN branch)
  - LAN username: `SDKConst.DEVICE_USER_NAME` = `"adminapp2"`
  - Inner password is OAC: `DeviceList.java:198`
    `device.setUnlockPassword(qvDevice.getAuthCode())`
  - Variant beans: `OpenLockContent.java`, `DeviceUnlockContent.java`
