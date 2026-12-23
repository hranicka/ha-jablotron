# Configuration

## Setup (Config Flow)

The config flow runs when a user adds the `Jablotron Cloud` integration through Home Assistant UI:

1. **Settings → Devices & Services → Add Integration → Jablotron Cloud**

### Step 1 — Credentials

| Field | Required | Description |
|-------|----------|-------------|
| Email (username) | Yes | Jablotron account email address. Surrounding whitespace is trimmed before validation and storage |
| Password | Yes | Jablotron account password (stored exactly as entered, including any leading/trailing spaces — see [Storage Locations](#storage-locations)) |
| Service ID | No | Specific numeric service identifier for multi-service accounts (house, car, etc.). Surrounding whitespace is trimmed before validation and storage. When empty, the integration auto-discovers the first enabled JA-100 service on the account |
| PGM Control Code | No | Optional PIN for controlling PGM outputs. Surrounding whitespace is trimmed before storage. If omitted, no PGM switches are created and PGM outputs appear as read-only binary sensors. Set it only if you need PGM switching |

On submit: submitted `username`, `service_id` and `pgm_code` are trimmed of surrounding whitespace (the password is preserved exactly as entered), and credentials are tested by calling `client.login()` followed by `client.get_status()`. The returned status is used to discover available temperature sensors for the optional naming step. A configured `service_id` must be numeric and is matched exactly in API responses (the client trims surrounding whitespace; there is no fallback to another service's data).

The integration talks to the MyJABLOTRON mobile API v2.2 (`api.jablonet.net`). The old web API on `www.jablonet.net` is closed to non-browser clients (see `docs/api-reference.md`).

### Step 2 — Sensor Naming (conditional)

If the API returns temperature sensors, this step appears:

| Field | Default | Description |
|-------|---------|-------------|
| Custom name per sensor | "Teploměr {sensor_id}" | Override for each discovered temperature sensor |

The custom names are stored in `entry.data["sensor_names"]` and reused at every entity creation. Users can also rename sensors later through the Home Assistant UI.

### Reauth Flow

Triggered automatically by Home Assistant when `ConfigEntryAuthFailed` is raised (usually after `JablotronAuthError` during a coordinator update):

1. Config flow starts with the existing entry in context; the form pre-fills the username (service ID and PGM code are not editable in reauth and are preserved)
2. User enters the new username/password; surrounding whitespace is trimmed from the username while the password is preserved exactly as entered
3. Credentials are validated against the existing entry's `service_id` via `login()` + `get_status()`; invalid credentials show `invalid_auth`, other failures show `cannot_connect`
4. If the username changed, it is checked against other entries (`already_configured` aborts on conflict) and the entry's `unique_id` and title are updated
5. `entry.data` is updated; `service_id`, `pgm_code` and `sensor_names` are kept. A loaded entry reloads through its update listener; an entry that is not loaded gets an explicit scheduled reload. The flow then aborts with `reauth_successful`

## Options Flow (Post-Setup)

Accessed from device configuration page → three dots → Options:

| Field | Default / Range | Description |
|-------|-----------------|-------------|
| Username | — | Pre-filled; surrounding whitespace is stripped. Leaving it blank keeps the current username |
| Password | — | Leave blank to keep the current password; any non-empty password is stored exactly as entered (surrounding whitespace is preserved, not stripped) |
| Service ID | — | Numeric service identifier; surrounding whitespace is stripped. Changing it validates the new service |
| PGM Control Code | — | PIN for PGM switching; surrounding whitespace is stripped. Removing it converts switches back to binary sensors on reload |
| Update interval (seconds) | `300` (positive int, **minimum 30**) | Seconds between coordinator polls; lower = more frequent API calls |
| Request timeout (seconds) | `10` (positive int) | Per HTTP request timeout; raise if API is slow |
| Retry delay (seconds) | `300` (positive int) | Backoff period when login/session recovery fails |

Submitted username, service_id and pgm_code values are stripped of surrounding whitespace. A non-empty password is used exactly as entered (not trimmed); leaving the password field empty keeps the current password. If any credential/service/PGM field actually changes, a temporary client is used to log in and fetch status (`get_status()`, validating the new credentials and service ID) before saving; validation failures show `invalid_auth_new` / `cannot_connect`, and a username conflict shows `already_configured`. The PGM code itself is only exercised when a PGM is controlled. Changed entry data and the new options are written in one update and the entry reloads once through the update listener. Toggle-only option changes (`scan_interval`, `timeout`, `retry_delay`) also save and reload via the update listener.

## Storage Locations

### Config Entry Data

Stored in Home Assistant's `.storage/core.config_entries` file:

```json
{
  "data": {
    "username": "user@example.com",
    "password": "your-account-password",
    "service_id": "12345",
    "sensor_names": {"040": "Venku", "046": "Kotel"},
    "pgm_code": "1234"
  },
  "options": {
    "scan_interval": 300,
    "timeout": 10,
    "retry_delay": 300
  }
}
```

> **Security note**: Home Assistant does **not** encrypt config entry data.
> The Jablotron password and optional PGM code are stored as plaintext JSON in
> `.storage/core.config_entries` unless you protect the Home Assistant
> configuration directory and backups yourself (restricted filesystem
> permissions, encrypted disk/backups, etc.). Prefer a least-privilege
> Jablotron account that only has access to the services you need, and only
> set `pgm_code` when you actually use PGM switching.

### In-Memory State

During runtime, `hass.data["jablotron_web"][entry_id]` holds:

```python
{
    "coordinator": DataUpdateCoordinator,  # .last_updated = Unix timestamp of latest successful update
    "client": JablotronClient,
}
```

## Multi-Device / Multi-Service Setup

Each Home Assistant config entry is tied to **one** Jablotron account email (the entry's `unique_id` is the username) and connects to **one** Jablotron service (house, car, etc.) at a time. The optional `service_id` selects the service/panel for that entry; when empty, the integration auto-discovers the first enabled JA-100 service on the account.

- Adding another config entry for the same account email is rejected and the config flow aborts with `already_configured` (one entry per email).
- To switch to another service on the same account, change `service_id` in that entry's **Options**. The change is validated and the entry reloads; only one service is monitored per entry at a time.
- There is no support for multiple simultaneous entries using the same Jablotron account email.

## Install via HACS

The project is a HACS custom repository:

1. **HACS → Integrations → Three dots → Custom repositories**
2. URL: `https://github.com/hranicka/ha-jablotron`, Category: Integration
3. **HACS → Integrations → Search "Jablotron Cloud" → Download**
4. Restart Home Assistant
5. Settings → Devices & Services → Add Integration → Jablotron Cloud

Metadata in `hacs.json`:

```json
{
  "name": "Jablotron Cloud",
  "render_readme": true,
  "filename": "jablotron_web.zip",
  "homeassistant": "2025.12.0",
  "content_in_root": false
}
```

## Manual Installation

```bash
cp -r custom_components/jablotron_web /config/custom_components/
# Restart Home Assistant
```

## Services

Two services are available after setup:

### `jablotron_web.reload`

Reloads all Jablotron Cloud config entries. Use after upgrading the component or changing configuration (e.g., adding `pgm_code` or enabling new devices). Entities are only discovered during setup/reload, so new sensors or PGMs are not picked up until a reload.

```yaml
service: jablotron_web.reload
```

### `jablotron_web.update`

Forces an immediate data update for all coordinators, bypassing the normal scan interval:

```yaml
service: jablotron_web.update
```

Also accessible per-entry via the Force Update button entity.
