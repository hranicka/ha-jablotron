# Architecture Overview

Home Assistant custom component for Jablotron JA-100 alarm systems, connecting via the MyJABLOTRON mobile API v2.2 (`api.jablonet.net`) — the same API the official mobile app uses. (The old `www.jablonet.net` web endpoints are closed to non-browser clients since the 2026 web rework.)

## Core Components

### `__init__.py` — Integration Entry Point

Handles the Home Assistant config entry lifecycle: setup, reload, unload. Creates a `JablotronClient`, a `DataUpdateCoordinator`, and forwards to all platforms.

- **Platforms**: `SENSOR`, `BINARY_SENSOR`, `SWITCH`, `BUTTON`
- **Data flow**: Stores `{"coordinator", "client"}` under `hass.data[DOMAIN][entry_id]`; the last successful update timestamp lives on `coordinator.last_updated`
- **First refresh** runs synchronously before any entities are created, ensuring data is available at entity setup time
- **Cleanup**: If the first refresh or platform setup fails, the client is closed (`await client.async_close()`) and setup errors propagate; platform setup failure also removes the entry from `hass.data`. On unload the client is closed (best-effort logout) and services are removed when the last entry unloads.

### `config_flow.py` — Configuration UI

Two handler classes:

1. **`JablotronConfigFlow`** — initial setup with 2 steps:
   - `user`: credentials + optional service_id and pgm_code; username, service_id and pgm_code are trimmed while the password is preserved exactly as entered; credentials are tested with `login()` + `get_status()`
   - `sensors`: customize temperature sensor names (auto-discovered from API)
   - `reauth`: triggered automatically when auth fails; pre-fills username, preserves existing `service_id`/`pgm_code`/`sensor_names`, validates against the existing `service_id`, updates `unique_id`/title on username change (with duplicate check), and avoids double reloads (loaded entries reload via the update listener; unloaded entries get a scheduled reload)

2. **`JablotronOptionsFlowHandler`** — post-setup options:
   - Trims submitted username/service_id/pgm_code; a non-empty password is used exactly as entered, while an empty password keeps the existing one
   - Validates changed credentials/service via a temporary client (`login()` + `get_status()`) before saving; duplicate username changes are rejected
   - Changes to credentials/service/PGM code and options are written together so the update listener reloads once
   - `scan_interval` must be at least 30 seconds; `timeout` and `retry_delay` are positive integers

### `jablotron_client.py` — API Client

HTTP wrapper over `api.jablonet.net` (MyJABLOTRON mobile API v2.2) with strict response validation and serialized session management:

- **Login**: `userAuthorize.json` establishes a `PHPSESSID` cookie session (request headers imitate the official mobile client — the API validates vendor headers). Success requires HTTP 200, a non-empty JSON object with `"http-code": 200`, and a session cookie; invalid credentials (`401` / `USER.LOGIN.INVALID-CREDENTIALS` / payload `http-code: 401`) raise `JablotronAuthError`; malformed bodies, wrong `http-code`, missing cookies, or transport errors raise `JablotronSessionError`.
- **Exceptions**: `JablotronError` base; `JablotronAuthError` (bad credentials → reauth), `JablotronNetworkError` (network/5xx/malformed API response), `JablotronSessionError` (recoverable session problem), `JablotronControlError` (rejected control command).
- **Strict response validation**: `_parse_json_object()` rejects empty/invalid/non-object/empty-object bodies (→ `JablotronNetworkError`). `_parse_api_response()` maps HTTP 401 / `USER.SESSION.EXPIRED` to `JablotronSessionError`; `dataUpdate.json` requires boolean `status: true` and a `data.service_data` list; `controlSegment.json` requires `status: true` (an explicit `status: false` becomes `JablotronControlError`).
- **Concurrency**: an `asyncio.Lock` serializes the whole `_with_session_handling()` sequence (initial login, API call, reset, re-login, retry). `reset_session_and_clear_retry()` and `async_close()` take the same lock; `async_close()` is safe to call twice.
- **Session recovery**: on HTTP 401 / `USER.SESSION.EXPIRED` (and `dataUpdate.json` `status:false`), resets cookies and re-logs-in immediately; if re-login fails or the API keeps failing, sets a configurable retry delay (default 5 min). Network/malformed-response errors are re-raised as `JablotronNetworkError` without re-login or session backoff; the coordinator retries at the next scan interval.
- **PGM control policy**: v2.2 does not report PGM reaction types, so the platform always calls `control_pgm(..., retry_on_relogin=False)` for every PGM — a command is never auto-retried after re-login (preventing double-firing pulse outputs). A rejected command (`status:false`) raises `JablotronControlError` without re-login or backoff.
- **Public methods**: `get_status()` for all sensor data, `control_pgm()` for PGM output control.
- **Service resolution**: uses the configured `service_id` (trimmed and required to be numeric), or auto-discovers the first enabled `JA100` service via `serviceListGet.json`. The adapter matches the requested `service_id` exactly and never falls back to another service's data.
- **Live temperatures**: `get_status()` also polls `JA100/thermoDevicesGet.json` — `dataUpdate.json`'s thermometer block is only a stale cache; live readings are joined by `THM-{segment_db_id}`. A non-session thermo fetch failure degrades gracefully to cached values; unknown-only thermometers are omitted.
- **Unknown states**: adapter maps missing/unrecognized segment states to `None` so entities report unknown instead of on/off.
- **Discovery limitation**: entities are created only during platform setup (entry setup/reload); new devices/sensors need a reload to appear.

### `v22_adapter.py` — Payload Translation

Pure functions translating the v2.2 `dataUpdate.json` response into the legacy
`stav.php`-shaped dict (`sekce`, `pgm`, `teplomery`, `pir`, `permissions`,
`timeStamp`) that the platforms consume, preserving the legacy ID numbering
(entity unique_ids depend on it). It always returns all legacy keys.

- Requires an exact `service_id` match; missing/empty/malformed `service_data` or no matching entry raises `ValueError`.
- Maps `unset` → `0`, `set`/`partialSet` → `1`, unknown/missing → `None`.
- Grants PGM control permission (legacy `permissions[stateName] = 1`) only with a configured PGM code, explicit `service_readonly` false/0, explicit `service_permissions.controls_pgs` true/1, and `segment_is_controllable: true`; everything else denies by default.
- PGM reaction is hardcoded to `pgorSwitchOnOff` (not reported by v2.2).
- Thermometers use zero-padded legacy keys (`040`), thermostats use `t`-prefixed keys (`t001`); live `thermoDevicesGet` values win over cached `dataUpdate` values, and non-numeric `"unknown"` entries are skipped (unknown-only sensors omitted).
- Keeps the legacy section `active: 1` constant; PIR has no confirmed v2.2 data source (defensive mapping only). Also no per-item timestamps for sections/PGMs.

### Platform Files

All platforms extend `CoordinatorEntity`, reading from the shared `DataUpdateCoordinator` data:

| File | Entities | Data Source |
|------|----------|-------------|
| `sensor.py` | Temperature sensors, Next Update timestamp | `teplomery` |
| `binary_sensor.py` | Alarm sections, PGM status | `sekce`, `pgm` (PIR data currently unavailable via the v2.2 API — see `docs/entities.md`) |
| `switch.py` | Controllable PGM outputs | `pgm` (requires pgm_code and explicit permissions) |
| `button.py` | Force update button | N/A (triggers coordinator refresh) |

### `services.py` — Custom Services

Two services registered under the `jablotron_web` domain:

- **`reload`**: Reload all config entries (discovers new sensors after upgrades or device changes; entity discovery only happens at setup/reload)
- **`update`**: Trigger immediate data refresh for all coordinators

Services are registered only on the first config entry and unregistered when the last one is removed.

## Data Flow

```
User adds integration (config_flow.py)
  → Validate credentials via jablotron_client.login() + get_status()
  → Discover temperature sensors from jablotron_client.get_status()
  → Create config entry with sensor names

Home Assistant calls __init__.py::async_setup_entry()
  → JablotronClient(username, password, service_id, hass, pgm_code=..., ...)
  → DataUpdateCoordinator(update_method=client.get_status, interval=scan_interval)
  → coordinator.async_config_entry_first_refresh()  ← triggers login if needed
    → session has no cookies? → login() [userAuthorize.json]
    → POST dataUpdate.json → strict validation → v22_adapter → {teplomery, pgm, sekce, pir, permissions}
    → POST JA100/thermoDevicesGet.json → live temperatures joined into teplomery
  → Forward to all 4 platforms (entities created from coordinator.data at setup/reload only)
  → Register custom services (first entry only)

Ongoing operation:
  Coordinator polls at scan_interval (default 300s, min 30s in options)
  On JablotronSessionError → automatic session recovery (serialized by client lock)
  On JablotronNetworkError → re-raised without re-login; coordinator retries next interval
  On JablotronAuthError → ConfigEntryAuthFailed → reauth flow

User controls PGM switch:
  switch._async_control_pgm(turn_on=True)
    → Set optimistic state (freezes coordinator updates)
    → client.control_pgm(pgm_id, 1, retry_on_relogin=False)  [all PGMs]
    → rejected command (status:false) → JablotronControlError (no re-login/backoff)
    → session expired → re-login, command NOT retried, surfaces error
    → coordinator.set_pgm_state() with response result
    → coordinator.async_request_refresh() → full sync
    → Clear optimistic state
```

## State Storage

Entities are keyed by `unique_id` under `hass.data["jablotron_web"][entry_id]`:

Pattern: `{entry_id}_{entity_type}_{id}`

- Temperature: `{entry_id}_teplomer_{sensor_id}`
- Sections: `{entry_id}_section_{section_id}`
- PGM (binary): `{entry_id}_pgm_{pgm_id}`
- PGM (switch): `{entry_id}_pgm_switch_{pgm_id}`
- PIR: `{entry_id}_pir_{pir_id}`
- Next update: `{entry_id}_next_update`

The coordinator stores the adapted API data in `coordinator.data`. All entities read from this shared dict; missing/unknown states map to `None` (HA unknown). After a PGM control command, the switch updates the cached state via `coordinator.set_pgm_state(pgm_id, stav, ts)` — the single sanctioned mutation path for coordinator data during normal operation (`JablotronDataCoordinator` in `__init__.py`).

Because PGM binary sensors and switches use different unique IDs (`_pgm_` vs
`_pgm_switch_`), changing `pgm_code` or permissions can leave stale/orphan
registry entities behind; they must be removed manually. New PGM/section/
temperature entities are only created on setup/reload.

## Version Info

- **Component version**: 0.3.0 (`manifest.json`; see `CHANGELOG.md`) — API migration to MyJABLOTRON mobile API v2.2 shipped as tag 0.2.0
- **HA minimum**: 2025.12.0 (`hacs.json`) — `ConfigFlowResult`, automatic `OptionsFlow.config_entry`, and explicit `DataUpdateCoordinator(config_entry=...)`
- **Integration type**: hub (aggregation, forwards to platforms)
- **IoT class**: cloud_polling
