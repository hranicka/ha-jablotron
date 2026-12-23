# Jablotron Web Integration for Home Assistant

Custom Home Assistant integration for Jablotron JA-100 alarm systems. It uses
the MyJABLOTRON mobile API v2.2 (`api.jablonet.net`) — the same API as the
official mobile app. The old `www.jablonet.net` web API is closed to
non-browser clients, so there is no browser-style web login.

## Features

- **Mobile API v2.2 session management** — `userAuthorize.json` login with
  mobile-client headers and a session cookie, strict response validation, and
  serialized requests via an `asyncio.Lock`
- **Automatic session recovery** — re-login and retry on session expiry, with
  a configurable retry delay when recovery fails
- **Reauth flow** — triggered when credentials become invalid; preserves
  `service_id`, `pgm_code`, and custom sensor names
- **Temperature sensors** — live values from `JA100/thermoDevicesGet.json`
  (preferred over the stale `dataUpdate.json` cache), customizable names,
  `unknown`-only entries omitted
- **Alarm sections** — binary sensors for armed/disarmed state; unknown or
  missing API states show as Home Assistant `unknown`
- **PGM outputs** — read-only binary sensors by default, or controllable
  switches when a `pgm_code` is configured **and** the Jablotron account and
  segment explicitly allow PGM control
- **Multi-service support** — optional numeric `service_id` (exact match, no
  fallback to another service); otherwise the first enabled JA-100 service is
  auto-discovered
- **Configurable polling** — scan interval (minimum 30 seconds), request
  timeout, and retry delay
- **Helper entities/services** — Next Update sensor, Force Update button,
  `jablotron_web.reload` and `jablotron_web.update` services
- **Optional YAML alternative** — see `docs/static-sensors.md`

## Limitations

- **No PIR motion sensors**: the v2.2 mobile API does not expose PIR data.
- **Discovery only at setup/reload**: new sensors, sections or PGMs added to
  your Jablotron account appear only after reloading the integration (for
  example via `jablotron_web.reload`).
- **PGM reaction type is not reported**: all PGMs are treated as
  `pgorSwitchOnOff`. To avoid double-firing pulse outputs, **no PGM command is
  automatically retried after re-login**; rejected commands raise an error
  without re-login or retry backoff.
- **PGM registry changes**: binary sensors and switches use different unique
  IDs (`_pgm_` vs `_pgm_switch_`), so adding/removing `pgm_code` or changing
  permissions can leave stale/orphan registry entities to remove manually.
- **Unofficial API**: this integration relies on an undocumented mobile API
  that may change or become unavailable without notice. No warranty or
  availability guarantee is provided.

## Installation

### Via HACS (Recommended)

1. **HACS → Integrations → ⋮ → Custom repositories**
   - Repository: `https://github.com/hranicka/ha-jablotron`
   - Category: Integration
2. Install **Jablotron Web** from HACS and restart Home Assistant
3. **Settings → Devices & Services → Add Integration → Jablotron Web**

### Manual Installation

```bash
cp -r custom_components/jablotron_web /config/custom_components/
# Restart Home Assistant
```

## Configuration

Setup asks for:

1. **Email and password** for your Jablotron account
2. **Service ID** (optional): numeric ID for a specific service (house, car,
   etc.); leave empty to auto-discover the first enabled JA-100 service
3. **PGM Control Code** (optional): required for PGM switches; without it all
   PGMs are read-only binary sensors
4. **Sensor names** (conditional): customize discovered temperature sensors

Options (**Settings → Devices & Services → Jablotron Web → Configure**) let
you update credentials/service/PGM code (changes to credentials/service are
validated via the API before saving; blank password keeps the current one;
input is trimmed) and adjust update interval (min 30 s), request timeout, and
retry delay. Reauthentication runs automatically when the API rejects
credentials.

## Services

```yaml
# Reload all Jablotron Web entries (also discovers new entities)
service: jablotron_web.reload

# Force an immediate data refresh
service: jablotron_web.update
```

## Security Notes

- Home Assistant stores config entry data in `.storage/core.config_entries` as
  **plaintext JSON** unless you protect the Home Assistant configuration and
  backups yourself. This includes your Jablotron password and the optional PGM
  code. Restrict filesystem access and encrypt/protect backups.
- Use a least-privilege Jablotron account and only set `pgm_code` if you need
  PGM switching.
- Prefer `JABLOTRON_PASSWORD` or the interactive prompt with `test_jablonet.py`
  instead of passing the password as a command-line argument.

## Troubleshooting

Enable debug logging:

```yaml
logger:
  logs:
    custom_components.jablotron_web: debug
```

Probe the API with real credentials (read-only — never triggers control calls):

```bash
python test_jablonet.py <username> [password] [service_id]
# or keep the password out of shell history / prompt for it:
JABLOTRON_PASSWORD=... python test_jablonet.py <username> [service_id]
python test_jablonet.py <username>
```

## Documentation

- **[docs/configuration.md](../../docs/configuration.md)** — setup, options, services, storage/security
- **[docs/entities.md](../../docs/entities.md)** — entities, attributes, limitations
- **[docs/session-management.md](../../docs/session-management.md)** — authentication, validation, recovery, cleanup
- **[docs/architecture.md](../../docs/architecture.md)** — architecture and data flow
- **[docs/api-reference.md](../../docs/api-reference.md)** — API endpoints and payload notes
- **[docs/static-sensors.md](../../docs/static-sensors.md)** — YAML-based REST sensor alternative
