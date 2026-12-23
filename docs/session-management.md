# Session Management & Error Handling

This document covers how the integration handles authentication, session recovery, retry delays, concurrency, cleanup, and the various failure modes.

## Exception Hierarchy

```
JablotronError                       # Base exception for all Jablotron errors
├── JablotronAuthError               # Authentication failed (wrong credentials)
├── JablotronNetworkError            # Network / server errors and malformed API responses
├── JablotronSessionError            # Session-level issues resolvable by re-login
└── JablotronControlError            # Rejected control command (not fixed by re-login)
```

## Login Validation

`login()` POSTs `{"login": ..., "password": ...}` to `userAuthorize.json` on
`api.jablonet.net`. The response is validated strictly:

- The HTTP request is sent with `raise_http_errors=False` so the error body can be inspected. Network or unexpected errors from the HTTP layer are wrapped in `JablotronSessionError` (the coordinator's initial-login path only arms its retry delay for session errors).
- The body must be a non-empty JSON object. Empty bodies, invalid JSON, non-object JSON and `{}` are rejected.
- Invalid credentials are classified as `JablotronAuthError` when the HTTP status is `401`, the payload contains error code `USER.LOGIN.INVALID-CREDENTIALS`, or the payload reports `"http-code": 401` (even if the body is otherwise non-conforming).
- Otherwise a missing/incorrect `http-code` (must be `200`), a non-200 HTTP status, a malformed body, or a missing session cookie in the cookie jar raise `JablotronSessionError`.
- Success requires HTTP `200`, JSON object with `"http-code": 200`, and an established session cookie (e.g. `PHPSESSID`). The official mobile-client headers (`User-Agent`, `x-vendor-id`, `x-client-version`) are sent on every request.

## Strict API Response Validation

All data/control calls use the same JSON parsing helpers:

- `_parse_json_object()` requires a non-empty JSON object. Empty/whitespace bodies, invalid JSON, non-object JSON and empty objects raise `JablotronNetworkError`.
- `_parse_api_response()` raises `JablotronSessionError` for HTTP `401` or an error code `USER.SESSION.EXPIRED` (even when the body is empty/malformed on HTTP 401). Other parsing failures raise `JablotronNetworkError`.
- `dataUpdate.json` additionally requires boolean `status: true` and a `data.service_data` list; missing/incorrect fields raise `JablotronNetworkError`. An explicit `status: false` is treated as `JablotronSessionError` so the normal session-recovery path runs (long-lived sessions have been observed returning HTTP 200 + `status: false` with no error code).
- `controlSegment.json` requires `status: true` for success. Invalid JSON, a missing/non-true `status`, or a non-200 HTTP status raise `JablotronNetworkError`; an explicit `status: false` raises `JablotronControlError` (see below). HTTP 401 / `USER.SESSION.EXPIRED` is still a session error.

## Normal Session Recovery (No Delay)

The most common failure — the API session expires while the coordinator is polling.

**Detection**: `dataUpdate.json` (or any data/control call) returns HTTP 401 / `USER.SESSION.EXPIRED`, or `dataUpdate.json` returns HTTP 200 with `status: false` → the client raises `JablotronSessionError`.

**Recovery flow** (inside `_with_session_handling()`):

1. Catch `JablotronSessionError` from the API call
2. Call `_reset_session()` — clears cookies, closes the aiohttp session, sets it to None
3. Attempt re-login immediately (no delay)
4. If re-login succeeds → retry the original API call, unless `retry_on_relogin=False`
5. If the retried API call fails again with a session error (sticky expiry) → arm the retry delay
6. Return data on success

**Recovery time**: 2–5 seconds (two requests: re-login + retry).

### PGM control is never automatically retried after re-login

`control_pgm()` accepts `retry_on_relogin` (default `True`), but the switch
platform always passes `retry_on_relogin=False` for **all** PGMs. The v2.2
mobile API does not report the PGM reaction type, so a pulse output cannot be
distinguished from a bistable one; retrying a command that may already have
executed could fire a pulse twice.

If the session expires while a PGM command is in flight:

1. The client resets the session and re-authenticates immediately.
2. Because `retry_on_relogin=False`, it does **not** re-send the command. It raises `JablotronSessionError` ("Command not retried after session recovery").
3. No retry delay is armed (the session is healthy again); the switch reports an error and the authoritative state arrives with the next status poll.

### Rejected control commands (`JablotronControlError`)

`controlSegment.json` returning `status: false` (for example a wrong control
code or missing permission) means the command was rejected, not that the
session is dead. The client raises `JablotronControlError`:

- No session reset, no re-login, no retry delay/backoff.
- The error propagates immediately through `control_pgm()` to the switch, which surfaces it as a Home Assistant error.
- The cached state is reconciled on the next status poll.

## Delayed Recovery (Retry Backoff)

When **re-login itself fails** (wrong credentials, network down, API unreachable — any error), or when the API keeps failing after a successful re-login.

**Flow**:

1. Catch `JablotronSessionError` from original API call → attempt re-login
2. Re-login fails, *or* the retried API call fails again with a session error
3. Set `_next_retry_time = now + retry_delay` (default 300 seconds / 5 minutes)
4. Raise the error up to the coordinator

**Coordinator behavior during retry delay**:

1. Before every update, coordinator calls `client.get_next_retry_time()`
2. If returned value exists AND is in the future → skip API call entirely
3. Raise `UpdateFailed` with a human-readable message: "Session error - retrying in X minutes Y seconds"
4. All entities show as "Unavailable" (Home Assistant marks them unavailable)

**When delay expires**:

1. Next coordinated update checks `get_next_retry_time()` — value is now in the past
2. Calls `client.reset_session_and_clear_retry()` under the client lock → clears the timer and fully resets the session
3. Proceeds with normal API call and recovery flow

## Initial Login Failure

If the very first login fails (coordinator's first refresh or config flow validation):

1. `_with_session_handling()` catches `JablotronSessionError` during initial login
2. Sets retry delay immediately: `_next_retry_time = now + retry_delay`
3. Raises `JablotronSessionError` → coordinator raises `UpdateFailed`
4. Home Assistant shows the entities as unavailable; no reauth flow is triggered
5. Subsequent coordinator polls hit the delay check and skip

If the initial login fails with `JablotronAuthError` (invalid credentials), the
coordinator raises `ConfigEntryAuthFailed` instead, which triggers the reauth
flow. No retry delay is armed in that case.

In config/reauth/options flow validation, `JablotronAuthError` is shown as an
authentication error and other failures as a connection error.

## Network and Transient Errors

Network/transient errors during an API call (timeouts, DNS/connection failures,
5xx responses) and malformed API responses are raised as
`JablotronNetworkError`:

- They are re-raised as-is by `_with_session_handling()` — **no session reset, no re-login, and no session retry delay**.
- The coordinator catches them and raises `UpdateFailed`; Home Assistant retries at the next scheduled scan interval.
- Exception: during `get_status()`, a non-session failure of the auxiliary `thermoDevicesGet.json` request is logged and degraded to cached `dataUpdate` thermometer values so the rest of the poll still succeeds. A session error from that request is still re-raised.
- Network errors during `login()` (initial or re-login) are wrapped/treated as session failures, so the session recovery/backoff paths above apply.

## Concurrency and Cleanup

- `JablotronClient` holds an `asyncio.Lock`. `_with_session_handling()` keeps it for the entire sequence (initial login, API call, session reset, re-login, optional retry) so concurrent `get_status()` / `control_pgm()` calls cannot interleave or close a session another call is using.
- `reset_session_and_clear_retry()` and `async_close()` also acquire the lock.
- `async_close()` is idempotent/safe to call twice: it attempts a best-effort `logout.json` POST (5 s timeout, errors ignored) when a session with cookies exists, then closes the aiohttp session and clears `self.session`.
- The integration calls `async_close()` on unload and during setup cleanup: if the first coordinator refresh fails, or platform forwarding fails, the client is closed before the exception propagates (platform failure also removes the entry from `hass.data`).

## Reset Session

Called in these places:

1. **On every `JablotronSessionError`** from an API call (automatic recovery)
2. **When retry delay expires** (`reset_session_and_clear_retry()`), called by coordinator to clear cached state before retrying
3. **On integration unload / setup failure cleanup** (`async_close()`)

Implementation clears the cookie jar, closes the aiohttp session, and sets `self.session = None`. Next request creates a fresh session. On close the client logs out (`logout.json`) before closing the session.

## Error Scenarios Summary

| Scenario | Trigger | Recovery mechanism | Delay | UI state |
|----------|---------|-------------------|-------|----------|
| Session expired mid-poll | API returns HTTP 401 / `USER.SESSION.EXPIRED`, or status fetch `status:false` | Re-login + immediate retry | None (2-5s) | Entities stay available |
| PGM control session expired | HTTP 401 / `USER.SESSION.EXPIRED` during `controlSegment.json` | Re-login; command **not** retried (`retry_on_relogin=False`) | None (no delay) | Control action fails; next poll reconciles |
| PGM control rejected | `status:false` (wrong code / missing permission) | `JablotronControlError` propagates — no re-login | None | Control action fails; next poll reconciles |
| Re-login fails | Credentials invalid, network down | Set retry delay | Configurable (default 5 min) | "Unavailable" |
| API fails again after re-login | Sticky server-side expiry | Set retry delay | Configurable | "Unavailable" |
| Network/transient error on status fetch | Timeout, DNS failure, 5xx, malformed/invalid response | Re-raised as `JablotronNetworkError` (no re-login) | No session retry delay; coordinator retries next scan interval | "Unavailable" until next successful poll |
| Auxiliary thermometer fetch fails (non-session) | Timeout, 5xx, malformed response | Logged warning; cached `dataUpdate` values used | None | Poll succeeds with cached values |
| Initial login fails (network) | Network/API down at setup | Wrapped as session error; retry delay set | Configurable | "Unavailable" |
| Initial login fails (credentials) | Wrong username/password | `JablotronAuthError` propagates; no delay | — | Reauth flow |

## Configuration Constants (from `const.py`)

| Constant | Default | Description | Configurable via options flow? |
|----------|---------|-------------|-------------------------------|
| `DEFAULT_SCAN_INTERVAL` | 300 | Coordinator poll interval in seconds (options flow enforces minimum 30) | Yes — "Update interval" |
| `DEFAULT_TIMEOUT` | 10 | HTTP request timeout per call in seconds | Yes — "Request timeout" |
| `DEFAULT_RETRY_DELAY` | 300 | Backoff period when recovery fails, in seconds | Yes — "Retry delay" |

## Debug Logging

Enable with:

```yaml
logger:
  logs:
    custom_components.jablotron_web: debug
```

**Key log messages** (chronological order during normal operation):

1. `"Performing login to the MyJABLOTRON API (api.jablonet.net)"` — login started
2. `"Login successful - API session established"` — session cookie obtained
3. `"No session found, performing initial login"` — on first API call or after reset
4. `"Discovered JA-100 service ..."` — service auto-discovery (only when no service ID is configured)
5. `"Attempting immediate re-login after session error"` — recovery attempted
6. `"Re-login successful"` — recovery succeeded
7. `"Re-login failed ..."` / `"API call failed again after re-login: ..."` — recovery failed, delay set
8. `"Waiting for retry delay to expire: Xm Ys remaining"` — skipping update during delay
9. `"API call failed: ..."` — non-session API error such as a rejected PGM control (`JablotronControlError`) propagated without re-login/backoff

## Test Script

A standalone script at `test_jablonet.py` probes the v2.2 API with real credentials for debugging:

```bash
python test_jablonet.py <username> <password> [service_id]
# or avoid the password in shell history:
JABLOTRON_PASSWORD=... python test_jablonet.py <username> [service_id]
# or omit the password to be prompted via getpass:
python test_jablonet.py <username>
```

Performs login (printing only HTTP status/error codes, never the raw login response), lists account services, dumps the raw `dataUpdate.json` response across API versions, probes `thermoDevicesGet.json` variants and access-token availability, and prints the legacy-shaped dict the integration builds from it. It never triggers control calls.
