# Golmar Intercom

Home Assistant integration for **Golmar ART 7W / G2Call+** video intercoms.

Adds an "Open Gate" button that triggers a one-shot unlock pulse on the
monitor — the same action as pressing the unlock key on the indoor handset.

## What works (v0.1.0)

- Manual gate unlock from a Home Assistant button entity
- `golmar.open_gate` service for automations
- Rate limiting and OAC caching (no cloud hit on every press)

## What does NOT work yet

- Doorbell call events
- Video stream
- Multi-door selection

## Requirements

- Golmar ART 7W monitor with **G2Call+ firmware**, reachable on your LAN
- A G2Call+ cloud account (the same one you use in the mobile app)
- Home Assistant on the same LAN as the monitor (for the unlock command)

## Disclaimer

Unofficial integration. Not affiliated with Golmar S.A. — protocol was
reverse-engineered from the public G2Call+ Android app.
