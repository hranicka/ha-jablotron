# AGENTS — Navigation Guide

This file helps LLM agents navigate the Jablotron Cloud integration codebase efficiently. Read these files before making changes or answering questions.

## Documentation Quick Map

| Task | Read first | Then if needed |
|------|-----------|----------------|
| **How does this component work?** | [docs/architecture.md](docs/architecture.md) | — |
| **What does the API look like?** | [docs/api-reference.md](docs/api-reference.md) | `test_jablonet.py` for a runnable example |
| **What entities are created?** | [docs/entities.md](docs/entities.md) | Read the specific platform file (`sensor.py`, `binary_sensor.py`, `switch.py`) |
| **How does session/login work?** | [docs/session-management.md](docs/session-management.md) | `jablotron_client.py` for implementation details |
| **What config options exist?** | [docs/configuration.md](docs/configuration.md) | `config_flow.py` and `const.py` |
| **Alternative YAML approach** | [docs/static-sensors.md](docs/static-sensors.md) | `static_sensors/jablotron_sensors.yaml` |
| **Tests** | `tests/conftest.py` | `tests/test_v22_adapter.py`, `tests/test_jablotron_client.py` |
| **Release history** | [CHANGELOG.md](CHANGELOG.md) | — |

## Core Files (in rough dependency order)

1. **[custom_components/jablotron_web/const.py](custom_components/jablotron_web/const.py)** — All constants, API URLs, defaults. The foundational reference.
2. **[custom_components/jablotron_web/manifest.json](custom_components/jablotron_web/manifest.json)** — HA integration metadata (version, domain, capabilities).
3. **[custom_components/jablotron_web/jablotron_client.py](custom_components/jablotron_web/jablotron_client.py)** — The single HTTP client. All API calls flow through here. Read this to understand authentication, validation, and session recovery.
4. **[custom_components/jablotron_web/v22_adapter.py](custom_components/jablotron_web/v22_adapter.py)** — Pure translation of v2.2 `dataUpdate.json` payloads into the legacy `stav.php`-shaped dict consumed by platforms.
5. **[custom_components/jablotron_web/__init__.py](custom_components/jablotron_web/__init__.py)** — Integration entry point. Sets up coordinator, manages lifecycle, dispatches to platforms.
6. **[custom_components/jablotron_web/config_flow.py](custom_components/jablotron_web/config_flow.py)** — UI config flow (setup, options, reauth).
7. **Platform files**: `sensor.py`, `binary_sensor.py`, `switch.py`, `button.py` — Entity definitions. All extend `CoordinatorEntity` and read from the shared coordinator data dict.

## Key Concepts at a Glance

- **Domain**: `jablotron_web` (from `const.py` and `manifest.json`)
- **Entry point**: `async_setup_entry()` in `__init__.py`
- **Central pattern**: One `DataUpdateCoordinator` per config entry fetches all data via `client.get_status()`. All entities read from `coordinator.data`.
- **Auth flow**: MyJABLOTRON mobile API v2.2 (`api.jablonet.net`) — JSON `POST userAuthorize.json` (`{"login", "password"}`) with mobile client headers (`User-Agent`, `x-vendor-id`, `x-client-version`) establishes a `PHPSESSID` cookie session. Success requires HTTP 200 + non-empty JSON object with `"http-code": 200` + a session cookie. There is no 4-step web login. Invalid credentials (`401` / `USER.LOGIN.INVALID-CREDENTIALS` / payload `http-code: 401`) raise `JablotronAuthError`; malformed/missing-cookie/transport failures raise `JablotronSessionError`.
- **Strict response validation**: API helpers require non-empty JSON objects. `dataUpdate.json` requires boolean `status: true` and a `data.service_data` list; invalid/missing fields raise `JablotronNetworkError`. HTTP 401 or `USER.SESSION.EXPIRED` raise `JablotronSessionError`; `dataUpdate.json` `status: false` is also treated as `JablotronSessionError` to trigger recovery. `controlSegment.json` `status: false` raises `JablotronControlError` (rejected command).
- **Session handling**: An `asyncio.Lock` serializes the whole `_with_session_handling()` flow (initial login, API call, reset, re-login, retry); `reset_session_and_clear_retry()` and `async_close()` use the same lock. On session error: reset cookies/session, immediate re-login, retry (unless `retry_on_relogin=False`). If re-login fails or the retried call still fails, arm configurable retry delay (default 5 min). Network/malformed-response errors are re-raised without re-login or session backoff (coordinator retries next scan interval). Control rejections (`JablotronControlError`) propagate without re-login/backoff. Setup failure and unload call `async_close()` (idempotent, best-effort logout).
- **Entity creation**: Only at setup/reload time from the coordinator's first refresh data (no dynamic add/remove per poll). New sensors/PGMs require reload. Missing/unknown API states map to `None` (HA `unknown`).
- **Service resolution**: Configured `service_id` is trimmed and must be numeric; adapter matches it exactly and never falls back to another service (missing/empty/malformed `service_data` raises `ValueError`). Without `service_id`, first enabled `JA100` service is auto-discovered.
- **PGM switches vs binary sensors**: Switches require a configured `pgm_code`, a switchable reaction, and permission. v2.2 does not report reaction type, so the adapter hardcodes `pgorSwitchOnOff`; permissions are deny-by-default and granted only with explicit `service_readonly` false/0 + `service_permissions.controls_pgs` true/1 + `segment_is_controllable: true` + `pgm_code`. Binary sensors use `{entry_id}_pgm_{pgm_id}`, switches use `{entry_id}_pgm_switch_{pgm_id}`; changing `pgm_code`/permissions can leave stale/orphan registry entities.
- **PGM retry policy**: Because pulse vs. bistable reactions are unknown, switches always call `control_pgm(..., retry_on_relogin=False)` for **all** PGMs. A command interrupted by session expiry is not re-sent after re-login (avoids double-firing pulses); the next status poll reconciles state.
- **No PIR**: v2.2 mobile API exposes no PIR motion data; adapter’s `pir` branch is defensive only.
- **Thermometers**: `dataUpdate.json` values are a stale cache (`"unknown"`); live readings come from `JA100/thermoDevicesGet.json` joined via `THM-{segment_db_id}`. Live values win; cached values are fallback; unknown-only sensors are omitted; non-session thermo fetch failures degrade gracefully.

## Where to Find Things

| Need | File(s) |
|------|---------|
| Change defaults (interval, timeout, retry delay) | `const.py` |
| Add new config field | `const.py` → `config_flow.py` |
| Change API URL or add endpoint | `const.py` + `jablotron_client.py` |
| Payload field mapping / state semantics | `v22_adapter.py` |
| New entity type | Create platform file + add to `PLATFORMS` in `__init__.py` |
| PGM control logic | `switch.py::_async_control_pgm()` and `jablotron_client.py::_control_pgm_internal()` |
| Entity naming / locale strings | `custom_components/jablotron_web/translations/en.json`, `custom_components/jablotron_web/translations/cs.json`, and `custom_components/jablotron_web/strings.json` |
| Service definitions (HA UI) | `custom_components/jablotron_web/services.yaml` |
| Automated tests | `tests/conftest.py`, `tests/test_v22_adapter.py`, `tests/test_jablotron_client.py` |

## Testing Changes

1. Run automated tests from the repo root (requires only `pytest`, `aiohttp`, `voluptuous`; Home Assistant is not needed — `tests/conftest.py` stubs minimal HA modules and loads `const.py`, `v22_adapter.py`, `jablotron_client.py` without executing `__init__.py`):
   ```bash
   python -m pytest -q
   ```
2. Compile checks / JSON validation:
   ```bash
   python3 -m compileall -q custom_components test_jablonet.py
   python3 -m json.tool custom_components/jablotron_web/manifest.json > /dev/null
   git diff --check
   ```
3. Probe real API connectivity (read-only — never triggers PGM outputs):
   ```bash
   python test_jablonet.py <email> [password] [service_id]
   # avoid password in shell history:
   JABLOTRON_PASSWORD=... python test_jablonet.py <email> [service_id]
   # or omit password to be prompted via getpass:
   python test_jablonet.py <email>
   ```
4. Install to HA: Copy `custom_components/` into `/config/custom_components/`, restart HA
5. Enable debug logging:
   ```yaml
   logger:
     logs:
       custom_components.jablotron_web: debug
   ```
6. Check entities in Developer Tools → States
