# Changelog

## 0.3.1 - 2026-12-26

### Added

- Local Home Assistant brand icons (`custom_components/jablotron_web/brand/icon.png`, `icon@2x.png`, `dark_icon.png`, `dark_icon@2x.png`) derived from `logo.png` so Jablotron Cloud displays a native icon in light and dark themes.

### Changed

- Renamed the integration display name from **Jablotron Web** to **Jablotron Cloud** in Home Assistant, HACS metadata, config/options UI, logs, and documentation. The internal domain (`jablotron_web`), config entries, services (`jablotron_web.reload` / `jablotron_web.update`), and storage paths are unchanged for backward compatibility.

## 0.3.0 - 2026-12-23

### Fixed

- Strict MyJABLOTRON API v2.2 response validation (login `http-code` and session cookie, JSON object parsing, `status:true`/`data.service_data` checks) and safe session handling: calls are serialized with an asyncio lock, sessions are cleaned up when setup fails or the entry unloads, and `async_close()` is idempotent.
- Exact `service_id` matching with no fallback to another service's data; unknown or missing segment states map to `None` instead of reporting on; PGM permissions deny by default unless the account/segment flags explicitly allow control; live thermometer readings are preferred over the stale cache and unknown-only sensors are omitted.
- Conservative PGM retry policy: v2.2 does not report PGM reaction types, so reactions default to `pgorSwitchOnOff` and no PGM command is retried automatically after re-login (avoiding double-firing pulse outputs). Rejected control commands raise `JablotronControlError` without re-login or retry backoff.
- Reauth and options flow fixes: duplicate abort handling, credential/service validation, correct reload behavior, input trimming (username/`service_id`/`pgm_code`; passwords preserved), and a 30-second minimum scan interval.
- Config flow trims whitespace from username, `service_id`, and `pgm_code` during initial setup, reauth, and options, while preserving passwords exactly as entered (including leading/trailing spaces).

### Added

- Automated pytest suite covering the v2.2 adapter (state mapping, exact service IDs, permissions, thermometer/thermostat handling, PGM reaction) and client session/response handling (login validation, status fetch, control errors, lock serialization, cleanup).
- `JABLOTRON_PASSWORD` environment variable / interactive `getpass` support in `test_jablonet.py`; the probe no longer prints raw login response bodies.

### Documentation

- Corrected documentation for configuration storage/security, session recovery and error handling, entity behavior and limitations, API validation, and the v2.2 mobile API implementation. Updated component metadata and READMEs for 0.3.0. Documented single-entry-per-account behavior (`unique_id` is the username; one service per entry, changed via Options) and marked the legacy YAML REST sensor approach as deprecated/non-functional.
