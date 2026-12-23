# Entities

All entities are created during platform setup (`async_setup_entry`) from the coordinator's data: `coordinator.data["sekce"]`, `["pgm"]`, `["teplomery"]`, and `["pir"]`.

> **Discovery limitation**: entities are **only** created at integration setup
> or reload. Sensors, sections, or PGMs added to your Jablotron account later
> will not appear until you reload the integration (or call
> `jablotron_web.reload`). Removed ones may leave stale entities in Home
> Assistant until cleaned up.

**Unknown states**: where the API state is missing or not recognized, the
adapter stores `None` and the entity reports Home Assistant's `unknown` state
instead of claiming the section/PGM/PIR is on or off. For thermometers, a
stale `"unknown"` cached value without a matching live reading means no sensor
is created for that entry.

## Temperature Sensors (`sensor.py`)

**Platform**: `SENSOR`

Each temperature entry in `coordinator.data["teplomery"]` creates one `SensorEntity` (thermometers use keys like `"040"`; thermostats are mapped into the same dict with `t`-prefixed keys like `"t001"`):

| Property | Value |
|----------|-------|
| Name | `Jablotron {custom_name}` (e.g., "Jablotron Venku") |
| Device class | `temperature` |
| State class | `MEASUREMENT` |
| Unit | °C (Celsius) |
| Unique ID | `{entry_id}_teplomer_{sensor_id}` |

**Value source**: `coordinator.data["teplomery"][sensor_id]["value"]` → float or `None` if missing/unparseable.

**Value selection (v2.2)**: live readings from `JA100/thermoDevicesGet.json` are preferred over the cached values in `dataUpdate.json` (joined via `segment_db_id` ↔ `THM-{id}`). Cached values are a fallback; entries whose only cached value is `"unknown"` (and have no live reading) are omitted. If the auxiliary thermo fetch fails, cached values are used and the rest of the poll succeeds.

**Attributes**:
- `sensor_id` — API sensor key (e.g., `"040"` or `"t001"`)
- `state_name` — API identifier (e.g., `"THERMOMETER_40"`, `"THERMOSTAT_1"`)
- `timestamp` — Unix timestamp from the live `last-temperature-time` or cached `segment_informations_time` (only present when known)

**Custom naming**: During config flow, each discovered temperature sensor can be given a custom name. Stored in `entry.data["sensor_names"]`. Default format: "Teploměr {sensor_id}".

---

## Next Update Sensor (`sensor.py`)

**Platform**: `SENSOR`

A single entity showing when the next periodic update will occur:

| Property | Value |
|----------|-------|
| Name | `Jablotron Next Update` |
| Device class | `TIMESTAMP` |
| Unique ID | `{entry_id}_next_update` |
| Icon | `mdi:update` |

**Value source**: `coordinator.last_updated + coordinator.update_interval` — computed from the timestamp of the last successful update.

**Attributes**:
- `last_update` — ISO format of last successful update
- `next_update` — ISO format of scheduled next update
- `update_interval_seconds` / `update_interval_minutes` — polling interval
- `seconds_until_next_update` / `minutes_until_next_update` — countdown
- `last_update_success` — boolean (coordinator state)

**Availability**: Only available once at least one successful update has occurred (the coordinator's `last_updated` timestamp is set).

---

## Alarm Section Binary Sensors (`binary_sensor.py`)

**Platform**: `BINARY_SENSOR`

Each section in the API response creates one `BinarySensorEntity`:

| Property | Value |
|----------|-------|
| Name | `Jablotron {section_nazev}` (e.g., "Jablotron Garáž") |
| Device class | `SAFETY` |
| Unique ID | `{entry_id}_section_{section_id}` |

**Value source**: `coordinator.data["sekce"][section_id]["stav"]` — `0` = OFF (disarmed), `1` = ON (armed), `None` (unknown) when the API state is missing/unrecognized. In v2.2, `unset` maps to `0`, `set`/`partialSet` to `1`, and anything else to `None`.

**Attributes**:
- `section_id` — API section key (e.g., `"4"`)
- `nazev` — Section name in Czech
- `stav` — Raw state value (`0`, `1`, or `None`)
- `state_name` — API identifier (e.g., `"STATE_5"`)
- `active` — Legacy constant `1` kept for compatibility (not derived from a confirmed v2.2 field)
- `time` — Human-readable last state change timestamp (only if present; v2.2 currently provides no section timestamps)

---

## PGM Binary Sensors (`binary_sensor.py`)

**Platform**: `BINARY_SENSOR`

Each PGM output in the API response creates a binary sensor, **unless** all three conditions are met: (1) a `pgm_code` is configured, (2) the PGM reaction type is switchable (`pgorSwitchOnOff` or `pgorPulse`), and (3) the user has control permission. In that case, a switch entity is created instead (see below).

> **v2.2 API note**: the mobile API reports controllability through flags rather than the old `permissions` map — a PGM becomes a switch only when the account is explicitly not read-only with `controls_pgs` enabled, the segment is flagged `segment_is_controllable: true` **and** a `pgm_code` is configured; missing or malformed flags deny control by default. Non-controllable PGMs (indication outputs, door states) stay binary sensors. The PGM `reaction` type is not reported, so the adapter always sets `pgorSwitchOnOff`; pulse outputs cannot be distinguished from bistable ones.

| Property | Value |
|----------|-------|
| Name | `Jablotron {pgm_nazev}` (e.g., "Jablotron Osvětlení") |
| Unique ID | `{entry_id}_pgm_{pgm_id}` |

**Device class auto-detection** based on name keywords:

| Keywords in name | Device class |
|------------------|--------------|
| "dveře", "dvere", "door" | `DOOR` |
| "vrata", "gate", "garáž", "garage" | `GARAGE_DOOR` |
| "okno", "window" | `WINDOW` |
| "pohyb", "pir", "motion" | `MOTION` |
| "zvon", "doorbell", "bell" | `SOUND` |
| (any other) | `POWER` |

**Value source**: `coordinator.data["pgm"][pgm_id]["stav"]` — `0` = OFF, `1` = ON, `None` = unknown (missing/unrecognized API state; HA shows `unknown`).

**Attributes**:
- `pgm_id` — API PGM key (e.g., `"6"`)
- `nazev` — PGM name in Czech
- `stav` — Raw state value (`0`, `1`, or `None`)
- `state_name` — API identifier (e.g., `"PGM_7"`)
- `reaction` — Reaction type string (always `pgorSwitchOnOff` from the v2.2 adapter)
- `timestamp` / `time` — Only if present (v2.2 currently provides no PGM timestamps)

---

## PIR Motion Sensors (`binary_sensor.py`)

**Platform**: `BINARY_SENSOR`

> **Currently unavailable**: the v2.2 mobile API has no known data type that returns PIR motion data (the old web `stav.php` provided it). No PIR entities are created; the adapter has a defensive `pir` branch should a `data_type: "pir"` segment ever appear, but no source is currently known.

Each PIR sensor in the API response would create one binary sensor:

| Property | Value |
|----------|-------|
| Name | `Jablotron {pir_nazev}` (e.g., "Jablotron PIR Chodba") |
| Device class | `MOTION` |
| Unique ID | `{entry_id}_pir_{pir_id}` |

**Value source**: `coordinator.data["pir"][pir_id]["active"]` — `1` = ON (motion detected), `0` = OFF, `None` = unknown.

**Attributes**:
- `pir_id` — API PIR key (e.g., `"5"`)
- `nazev` — Sensor name in Czech
- `state_name` — API identifier (e.g., `"PPIR_6790289"`)
- `active` — Raw active state
- `type` — Device model (e.g., "JA-120PC")
- `last_picture` — Camera picture ID if available (`-1` means no camera, only shown when != -1)

---

## PGM Switches (`switch.py`)

**Platform**: `SWITCH`

Created **only** when all three conditions are met: (1) a `pgm_code` is configured in the entry data, (2) the PGM has a switchable reaction type (`pgorSwitchOnOff` or `pgorPulse`; the v2.2 adapter always emits `pgorSwitchOnOff`), and (3) the user has control permission (`permissions[stateName] == 1`, which the adapter grants only with explicit account/segment flags and a configured PGM code). If any condition fails, the PGM appears as a binary sensor instead.

| Property | Value |
|----------|-------|
| Name | `Jablotron {pgm_nazev}` |
| Unique ID | `{entry_id}_pgm_switch_{pgm_id}` |

**Value source**: `coordinator.data["pgm"][pgm_id]["stav"]` (or optimistic state during control operation); missing/unrecognized `stav` yields `None`/unknown.

**PGM reaction / pulse limitation**: v2.2 does not report whether a PGM is bistable or pulse-driven, so the adapter hardcodes `pgorSwitchOnOff`. To avoid firing a pulse twice, **no PGM command is retried automatically after re-login** (`retry_on_relogin=False` for every PGM). If the session expires while a command is in flight, the client re-authenticates but raises an error instead of re-sending; the next status poll reconciles the state. Rejected commands (`status: false`) raise `JablotronControlError` without re-login or retry backoff.

**Binary vs switch unique IDs / stale registry entities**: A PGM binary sensor uses `{entry_id}_pgm_{pgm_id}`, while a switch uses `{entry_id}_pgm_switch_{pgm_id}`. Adding/removing `pgm_code` or changing account/segment permissions changes which platform creates the entity, so Home Assistant may keep the old entity as an orphan/unavailable registry entry while creating the new one. Reload the integration and remove obsolete entities manually in the entity registry.

**Optimistic state management**: During a control operation, `_optimistic_state` temporarily freezes the switch to prevent coordinator updates from overwriting the UI:
1. Set `_optimistic_state = target_value` before API call
2. Clear it after successful API response processing OR on error (reverting to previous state)
3. Override `_handle_coordinator_update()` to skip coordinator writes while optimistic

**Control flow**:
1. `async_turn_on()` or `async_turn_off()` calls `_async_control_pgm(turn_on=True/False)`
2. Sets optimistic state, calls `client.control_pgm(pgm_id, command, retry_on_relogin=False)` with status 0 or 1 (all PGMs, so a session recovery never fires the command twice)
3. On success: reads `response["result"]`, updates the cached state via `coordinator.set_pgm_state()`
4. Clears optimistic state and triggers `coordinator.async_request_refresh()` to reconcile with the cloud
5. On failure (including `JablotronControlError` or session error after re-login): reverts to previous optimistic state and surfaces an error

**Attributes**: Same as PGM binary sensors (`pgm_id`, `nazev`, `stav`, `state_name`, `reaction`, timing info if present).

---

## Force Update Button (`button.py`)

**Platform**: `BUTTON`

A single entity per config entry for manual trigger of data refresh:

| Property | Value |
|----------|-------|
| Name | `Jablotron Force Update` |
| Unique ID | `{entry_id}_force_update` |
| Icon | `mdi:sync` |

**Availability**: Always `True` — users can press even when coordinator has pending errors.

**Behavior**: Calls `coordinator.async_request_refresh()` which triggers the full API fetch → session handling → data push to entities.

---

## Entity Creation Summary

When a config entry is set up or reloaded, all entities from all four platforms are created and added to Home Assistant in one batch. The number of entities is determined from `coordinator.data` at that time:

- 1 temperature sensor per entry in `teplomery` (often 0–5; thermometers and thermostats)
- + 1 next-update timestamp sensor
- 1 binary sensor per entry in `sekce` (typically 6–8 sections)
- N binary sensors or switches per entry in `pgm` (total PGMs minus switchable/controllable ones with `pgm_code`), typically 0–10
- M binary sensors per entry in `pir` (currently always 0 — see the PIR section above)

Entity count is determined at setup/reload time, so newly added Jablotron devices require an integration reload (`jablotron_web.reload` or reloading the entry) before entities appear.
