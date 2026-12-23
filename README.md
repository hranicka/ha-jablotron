# Jablotron Cloud Integration for Home Assistant

Home Assistant integration for Jablotron JA-100 alarm systems via the MyJABLOTRON mobile API v2.2 (`api.jablonet.net`), the same API the official mobile app uses. The old `www.jablonet.net` web API is closed to non-browser clients.

> **Unofficial API & credential storage**: this uses an unofficial, undocumented mobile API with **no warranty or availability guarantee** — the API may change or break at any time. Credentials (and the optional PGM code) are stored in Home Assistant config entry data in `.storage/core.config_entries` as **plaintext JSON** unless you secure Home Assistant and its backups. Use a least-privilege Jablotron account, protect HA storage/backups, and only set `pgm_code` when you need PGM switching. See [docs/configuration.md](docs/configuration.md#storage-locations).

## Features

- Automatic session management against mobile API v2.2 (`userAuthorize.json` + session cookie, strict response validation, serialized calls via an asyncio lock)
- Automatic re-login on session expiration; configurable retry delay when recovery fails; reauth flow when credentials change
- Temperature sensors with live `thermoDevicesGet.json` values preferred over the stale cache, customizable names
- Alarm sections as binary sensors (armed/disarmed)
- PGM outputs as read-only binary sensors or controllable switches (requires `pgm_code` and explicit Jablotron account/segment permissions); rejected controls error without re-login, and no PGM command is automatically retried after re-login
- One config entry per Jablotron account email (`unique_id` is the username); optional numeric `service_id` selects one service/panel per entry (exact match; auto-discovers the first enabled JA-100 service; change `service_id` in Options to switch services)
- Configurable polling interval (minimum 30 s), request timeout, and retry delay
- Next Update timestamp sensor, Force Update button, and `jablotron_web.reload` / `jablotron_web.update` services

## Limitations

- **No PIR motion sensors**: the v2.2 mobile API does not expose PIR data.
- **Entity discovery only at setup/reload**: new sensors, sections, or PGMs require reloading the integration; removed ones may leave stale entities.
- **Unknown states**: missing or unrecognized API states are reported as Home Assistant `unknown` instead of on/off.
- **PGM reaction type unknown**: the API does not report bistable vs. pulse; all PGMs are treated as `pgorSwitchOnOff` and no command is retried after session recovery (avoids double-firing pulses).
- **PGM registry changes**: binary sensors (`_pgm_`) and switches (`_pgm_switch_`) use different unique IDs, so changing `pgm_code`/permissions can leave orphan registry entities to remove manually.

## Installation

### Via HACS (Recommended)

1. Add custom repository: **HACS → Integrations → ⋮ → Custom repositories** → `https://github.com/hranicka/ha-jablotron` (Integration)
2. Install from HACS integration browser → restart Home Assistant
3. Configure: **Settings → Devices & Services → Add Integration → Jablotron Cloud**

### Manual Installation

```bash
mkdir -p /config/custom_components/
cp -r custom_components/jablotron_web /config/custom_components/
# Restart Home Assistant
```

## Getting Started

- **[docs/configuration.md](docs/configuration.md)** — Full setup guide, config options, multi-service selection, storage security, services reference
- **[docs/entities.md](docs/entities.md)** — What entities are created and how they behave
- **[docs/static-sensors.md](docs/static-sensors.md)** — Legacy YAML-based REST sensor notes (deprecated, non-functional since the 2026 web rework)

## Documentation

- **[docs/architecture.md](docs/architecture.md)** — System architecture, data flow, component structure
- **[docs/api-reference.md](docs/api-reference.md)** — Jablotron mobile API reference (auth flow, status, control endpoints, validation notes)
- **[docs/session-management.md](docs/session-management.md)** — Authentication, validation, session recovery, error handling, cleanup
- **[docs/configuration.md](docs/configuration.md)** — Setup, options, services, multi-service accounts
- **[docs/entities.md](docs/entities.md)** — Entity types, value sources, limitations, custom naming
- **[docs/static-sensors.md](docs/static-sensors.md)** — Deprecated, non-functional YAML REST sensor notes
- **[CHANGELOG.md](CHANGELOG.md)** — Release history

## Testing & Debugging

Run the automated test suite from the repo root (requires `pytest`, `aiohttp`, `voluptuous`; Home Assistant is not needed):

```bash
python -m pytest -q
```

Probe the API with real credentials (read-only — never triggers control calls):

```bash
python test_jablonet.py <username> [password] [service_id]
# avoid the password in shell history / prompt for it instead:
JABLOTRON_PASSWORD=... python test_jablonet.py <username> [service_id]
python test_jablonet.py <username>
```

Enable debug logging in Home Assistant:

```yaml
logger:
  logs:
    custom_components.jablotron_web: debug
```

## License

MIT License — see [LICENSE](LICENSE) for details.

**Disclaimer**: Educational use only, no warranty. Use at your own risk.
