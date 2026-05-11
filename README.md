# Golmar Intercom for Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://hacs.xyz)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Home Assistant custom integration for **Golmar ART 7W / G2Call+** video
intercoms. The first known working integration — the protocol was
reverse-engineered from the official G2Call+ Android app and is not
documented anywhere publicly.

Adds an **Open Gate** button entity that triggers a one-shot unlock
pulse on the monitor — the same action as pressing the unlock key on
the indoor handset.

---

## What works (v0.1.0)

- Manual gate unlock from a Home Assistant button entity
- `golmar.open_gate` service for use in automations and scripts
- Rate limiting (configurable max-per-hour and minimum gap)
- Caching of the cloud auth code so most presses skip the cloud round-trip
- Self-signed cert handling and automatic retry on transient monitor refusal

## What does NOT work yet

- Doorbell call events (incoming call notifications)
- Video stream
- Multi-door selection (only door 1 is exposed)
- Models other than the verified ART 7W + G2Call+ firmware

If you have a different Golmar model and want to help test, open an
issue — the protocol is likely the same on every monitor that uses the
G2Call+ app.

---

## Requirements

- A Golmar **ART 7W** monitor (or compatible) running **G2Call+** firmware,
  reachable on your local network
- A **G2Call+** cloud account (the email + password you use in the mobile app)
- Home Assistant running on the **same LAN** as the monitor — the unlock
  command is sent over LAN; the cloud is only used to fetch the
  `out-auth-code`

## Installation (HACS)

1. In HACS, open the menu → **Custom repositories**
2. Add `https://github.com/pablopr/homeassistant-golmar` with category
   **Integration**
3. Install **Golmar Intercom** and restart Home Assistant
4. Go to **Settings → Devices & Services → Add Integration → Golmar**
5. Enter your G2Call+ email, password, and the monitor's LAN IP

## Manual installation

Copy the `custom_components/golmar` folder into your Home Assistant
config directory's `custom_components/` and restart.

---

## Configuration

The integration is configured fully through the UI. Required fields:

| Field | Example | Notes |
|---|---|---|
| G2Call+ email | `you@example.com` | Same as the mobile app |
| G2Call+ password | `••••••••` | Same as the mobile app — sent only to the Golmar cloud |
| Monitor LAN IP | `192.168.1.20` | Find it in your router's DHCP table |
| Cloud host (advanced) | `golmar.qvcloud.net` | Leave the default |

After the entry is created, use **Configure** to tune the advanced
settings: rate limits, OAC cache TTL, HTTP timeouts.

---

## Using it

### Lovelace button card

```yaml
type: button
name: Portal
icon: mdi:gate-open
tap_action:
  action: call-service
  service: button.press
  target:
    entity_id: button.golmar_192_168_1_20_open_gate
hold_action:
  action: more-info
```

### Automation example — open gate when phone connects to home WiFi

```yaml
alias: Open gate on arrival
trigger:
  - platform: state
    entity_id: device_tracker.pablo_phone
    to: "home"
condition:
  - condition: time
    after: "07:00:00"
    before: "23:00:00"
action:
  - service: golmar.open_gate
    data:
      reason: "arrived home"
```

---

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| `cannot_connect` during setup | No internet, or the cloud host is wrong. Try again after a minute. |
| `invalid_auth` during setup | Wrong email/password — confirm you can log into the G2Call+ mobile app with the same credentials. |
| Button shows "Rate limited" toast | You unlocked too recently. Adjust the minimum-seconds setting in **Configure**. |
| First press after long idle silently fails | The monitor's HTTP port closes during deep idle — the integration retries after a configurable delay. Increase `monitor_retry_delay_s` if needed. |
| `monitor returned error=401` | The cached auth code is stale. The integration auto-invalidates and refreshes; press again. |

To enable verbose logging, add to your `configuration.yaml`:

```yaml
logger:
  default: warning
  logs:
    custom_components.golmar: debug
```

---

## Protocol & credits

The reverse-engineering of the Golmar G2Call+ protocol is documented in
[`docs/PROTOCOL.md`](docs/PROTOCOL.md). It was extracted by decompiling
the public Android app and matching it against captured traffic.

Original research and proof-of-concept:
[github.com/pablopr/golmar-research](https://github.com/pablopr/golmar-research)
(separate repo).

## Disclaimer

This is an unofficial integration. It is **not affiliated with, endorsed
by, or supported by Golmar S.A.** Golmar publishes no public API for
the ART 7W — every detail here comes from observation. Use at your own
risk.

## License

MIT — see [LICENSE](LICENSE).
