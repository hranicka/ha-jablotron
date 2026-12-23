"""Tests for the MyJABLOTRON v2.2 client session and response handling."""
from __future__ import annotations

import asyncio
import json
from urllib.parse import parse_qs

import pytest


class FakeCookieJar:
    """Minimal cookie jar exposing only what the client uses."""

    def __init__(self, cookies=("PHPSESSID=test-session",)):
        self.cookies = list(cookies)

    def __len__(self) -> int:
        return len(self.cookies)

    def clear(self) -> None:
        self.cookies.clear()


class FakeSession:
    """Minimal aiohttp.ClientSession stand-in."""

    def __init__(self, cookies=("PHPSESSID=test-session",)):
        self.cookie_jar = FakeCookieJar(cookies)
        self.closed = False
        self.close_calls = 0

    async def close(self) -> None:
        self.close_calls += 1
        self.closed = True


def make_client(
    client_module,
    *,
    pgm_code: str = "1234",
    service_id: str = "12345",
    retry_delay: int = 300,
):
    return client_module.JablotronClient(
        "user@example.com",
        "secret",
        service_id,
        hass=object(),
        pgm_code=pgm_code,
        timeout=10,
        retry_delay=retry_delay,
    )


def set_http_responses(monkeypatch, client, responses):
    """Replace client._http_request with a queued response provider."""
    queue = list(responses)
    calls: list[dict] = []

    async def fake_http(
        method,
        url,
        headers=None,
        data=None,
        timeout=None,
        *,
        raise_http_errors=True,
    ):
        calls.append(
            {
                "method": method,
                "url": url,
                "headers": headers,
                "data": data,
                "timeout": timeout,
                "raise_http_errors": raise_http_errors,
            }
        )
        if not queue:
            raise AssertionError(f"Unexpected HTTP request: {method} {url}")
        item = queue.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    monkeypatch.setattr(client, "_http_request", fake_http)
    return calls


def _data_update_payload(service_id: str = "12345") -> dict:
    return {
        "status": True,
        "data": {
            "service_data": [
                {
                    "service_id": service_id,
                    "data": [
                        {
                            "data_type": "section",
                            "data": {
                                "segments": [
                                    {
                                        "segment_id": "STATE_1",
                                        "segment_state": "unset",
                                        "segment_name": "Home",
                                    }
                                ]
                            },
                        }
                    ],
                }
            ]
        },
    }


# ===== login() =====


@pytest.mark.parametrize(
    "body",
    [
        "",
        "   ",
        "not-json",
        "{",
        "[]",
        "[1, 2]",
        '"ok"',
        "null",
        "42",
        "{}",
    ],
)
def test_login_rejects_empty_invalid_or_non_object_bodies(
    client_module, monkeypatch, body
):
    client = make_client(client_module)
    client.session = FakeSession()
    set_http_responses(monkeypatch, client, [(200, body)])

    with pytest.raises(client_module.JablotronSessionError):
        asyncio.run(client.login())


@pytest.mark.parametrize(
    "payload",
    [
        {"ok": True},
        {"http-code": 201},
        {"http-code": 500},
        {"http-code": "200"},
        {"http-code": None},
    ],
)
def test_login_rejects_missing_or_unexpected_http_code(
    client_module, monkeypatch, payload
):
    client = make_client(client_module)
    client.session = FakeSession()
    set_http_responses(monkeypatch, client, [(200, json.dumps(payload))])

    with pytest.raises(client_module.JablotronSessionError):
        asyncio.run(client.login())


@pytest.mark.parametrize(
    "make_session",
    [
        lambda: None,
        lambda: FakeSession(cookies=()),
    ],
)
def test_login_rejects_missing_session_cookie(client_module, monkeypatch, make_session):
    client = make_client(client_module)
    client.session = make_session()
    set_http_responses(monkeypatch, client, [(200, '{"http-code": 200}')])

    with pytest.raises(client_module.JablotronSessionError):
        asyncio.run(client.login())


def test_login_accepts_valid_response_with_session_cookie(client_module, monkeypatch):
    client = make_client(client_module)
    client.session = FakeSession(cookies=("PHPSESSID=abc",))
    calls = set_http_responses(
        monkeypatch,
        client,
        [(200, json.dumps({"http-code": 200, "errors": []}))],
    )

    asyncio.run(client.login())

    assert len(calls) == 1
    call = calls[0]
    assert call["method"] == "POST"
    assert call["url"] == client_module.API_USER_AUTHORIZE_URL
    assert call["raise_http_errors"] is False
    assert json.loads(call["data"]) == {
        "login": "user@example.com",
        "password": "secret",
    }


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (
            401,
            json.dumps(
                {
                    "http-code": 401,
                    "errors": [
                        {"code": "USER.LOGIN.INVALID-CREDENTIALS", "message": "bad"}
                    ],
                }
            ),
        ),
        (401, ""),
        (401, "not-json"),
        (
            200,
            json.dumps(
                {
                    "http-code": 200,
                    "errors": [{"code": "USER.LOGIN.INVALID-CREDENTIALS"}],
                }
            ),
        ),
        (200, json.dumps({"http-code": 401, "errors": []})),
    ],
)
def test_login_raises_auth_error_for_invalid_credentials(
    client_module, monkeypatch, status, body
):
    client = make_client(client_module)
    client.session = FakeSession()
    set_http_responses(monkeypatch, client, [(status, body)])

    with pytest.raises(client_module.JablotronAuthError):
        asyncio.run(client.login())


def test_login_wraps_network_error_as_session_error(client_module, monkeypatch):
    client = make_client(client_module)
    client.session = FakeSession()
    set_http_responses(
        monkeypatch,
        client,
        [client_module.JablotronNetworkError("offline")],
    )

    with pytest.raises(client_module.JablotronSessionError):
        asyncio.run(client.login())


# ===== _fetch_status() =====


@pytest.mark.parametrize(
    "body",
    ["", "   ", "not-json", "{", "[]", '"string"', "null", "42"],
)
def test_fetch_status_rejects_empty_or_invalid_json(client_module, monkeypatch, body):
    client = make_client(client_module)
    set_http_responses(monkeypatch, client, [(200, body)])

    with pytest.raises(client_module.JablotronNetworkError):
        asyncio.run(client._fetch_status())


@pytest.mark.parametrize(
    "payload",
    [
        {"data": {"service_data": []}},
        {"status": "true", "data": {"service_data": []}},
        {"status": 1, "data": {"service_data": []}},
        {"http-code": 200, "data": {"service_data": []}},
        {"status": True},
        {"status": True, "data": None},
        {"status": True, "data": {}},
        {"status": True, "data": {"service_data": None}},
        {"status": True, "data": {"service_data": {}}},
        {"status": True, "data": {"service_data": "bad"}},
    ],
)
def test_fetch_status_rejects_payload_without_status_true_and_service_data(
    client_module, monkeypatch, payload
):
    client = make_client(client_module)
    set_http_responses(monkeypatch, client, [(200, json.dumps(payload))])

    with pytest.raises(client_module.JablotronNetworkError):
        asyncio.run(client._fetch_status())


@pytest.mark.parametrize(
    "payload",
    [
        {"status": False},
        {"status": False, "error_message": "Session expired"},
        {"status": False, "error_status": "rejected"},
    ],
)
def test_fetch_status_status_false_raises_session_error(
    client_module, monkeypatch, payload
):
    client = make_client(client_module)
    set_http_responses(monkeypatch, client, [(200, json.dumps(payload))])

    with pytest.raises(client_module.JablotronSessionError):
        asyncio.run(client._fetch_status())


def test_fetch_status_accepts_minimal_valid_payload(client_module, monkeypatch):
    client = make_client(client_module)
    calls = set_http_responses(
        monkeypatch,
        client,
        [
            (200, json.dumps(_data_update_payload())),
            (200, json.dumps({"status": True, "data": {"states": []}})),
        ],
    )

    result = asyncio.run(client._fetch_status())

    assert len(calls) == 2
    assert calls[0]["url"] == client_module.API_DATA_UPDATE_URL
    assert calls[1]["url"] == client_module.API_THERMO_DEVICES_URL
    assert result["status"] == 200
    assert result["sekce"]["0"] == {
        "stav": 0,
        "nazev": "Home",
        "stateName": "STATE_1",
        "active": 1,
    }
    assert result["pgm"] == {}
    assert result["teplomery"] == {}
    assert result["pir"] == {}
    assert result["permissions"] == {}
    assert isinstance(result["timeStamp"], int)


def test_fetch_status_degrades_to_cached_values_when_thermo_fetch_fails(
    client_module, monkeypatch
):
    client = make_client(client_module)
    payload = _data_update_payload()
    payload["data"]["service_data"][0]["data"].append(
        {
            "data_type": "thermometer",
            "data": {
                "segments": [
                    {
                        "segment_id": "THERMOMETER_40",
                        "segment_informations": [{"value": 4.5}],
                    }
                ]
            },
        }
    )
    set_http_responses(
        monkeypatch,
        client,
        [
            (200, json.dumps(payload)),
            (200, "not-json"),
        ],
    )

    result = asyncio.run(client._fetch_status())

    assert result["teplomery"]["040"] == {
        "value": 4.5,
        "stateName": "THERMOMETER_40",
    }


def test_status_network_error_is_reraised_without_relogin_or_backoff(
    client_module, monkeypatch
):
    client = make_client(client_module)
    session = FakeSession()
    client.session = session

    async def fail_login():
        raise AssertionError("login must not be called for a malformed response")

    monkeypatch.setattr(client, "login", fail_login)
    set_http_responses(monkeypatch, client, [(200, "not-json")])

    with pytest.raises(client_module.JablotronNetworkError):
        asyncio.run(client.get_status())

    assert client._next_retry_time is None
    assert client.session is session
    assert session.closed is False


# ===== _control_pgm_internal() / control_pgm() =====


@pytest.mark.parametrize(
    ("requested_status", "expected_status"),
    [(1, "set"), (0, "unset")],
)
def test_control_pgm_internal_accepts_status_true(
    client_module, monkeypatch, requested_status, expected_status
):
    client = make_client(client_module, pgm_code="1234", service_id="12345")
    calls = set_http_responses(monkeypatch, client, [(200, '{"status": true}')])

    result = asyncio.run(client._control_pgm_internal("6", requested_status))

    assert result["result"] == requested_status
    assert isinstance(result["ts"], int)
    assert len(calls) == 1
    call = calls[0]
    assert call["method"] == "POST"
    assert call["url"] == client_module.API_CONTROL_SEGMENT_URL
    assert call["raise_http_errors"] is False
    form = parse_qs(call["data"])
    assert form["service"] == ["ja100"]
    assert form["serviceId"] == ["12345"]
    assert form["segmentId"] == ["PGM_7"]
    assert form["segmentKey"] == ["pgm_7"]
    assert form["expected_status"] == [expected_status]
    assert form["control_code"] == ["1234"]


def test_control_pgm_internal_rejects_status_false_as_control_error(
    client_module, monkeypatch
):
    client = make_client(client_module)
    set_http_responses(
        monkeypatch,
        client,
        [(200, json.dumps({"status": False, "error_message": "wrong code"}))],
    )

    with pytest.raises(client_module.JablotronControlError, match="wrong code") as excinfo:
        asyncio.run(client._control_pgm_internal("6", 1))

    assert not isinstance(excinfo.value, client_module.JablotronSessionError)


@pytest.mark.parametrize("body", ["", "   ", "not-json", "[]", '"ok"', "null"])
def test_control_pgm_internal_rejects_invalid_json_as_network_error(
    client_module, monkeypatch, body
):
    client = make_client(client_module)
    set_http_responses(monkeypatch, client, [(200, body)])

    with pytest.raises(client_module.JablotronNetworkError):
        asyncio.run(client._control_pgm_internal("6", 1))


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"ok": True},
        {"status": None},
        {"status": "true"},
        {"status": 1},
    ],
)
def test_control_pgm_internal_requires_status_true_for_success(
    client_module, monkeypatch, payload
):
    client = make_client(client_module)
    set_http_responses(monkeypatch, client, [(200, json.dumps(payload))])

    with pytest.raises(client_module.JablotronNetworkError):
        asyncio.run(client._control_pgm_internal("6", 1))


def test_control_rejection_does_not_relogin_or_arm_backoff(
    client_module, monkeypatch
):
    client = make_client(client_module, pgm_code="1234")
    session = FakeSession()
    client.session = session
    login_calls = []

    async def fail_login():
        login_calls.append("login")
        raise AssertionError("login must not be called for a control rejection")

    monkeypatch.setattr(client, "login", fail_login)
    set_http_responses(
        monkeypatch,
        client,
        [(200, json.dumps({"status": False, "error_message": "no permission"}))],
    )

    with pytest.raises(client_module.JablotronControlError, match="no permission"):
        asyncio.run(client.control_pgm("6", 1))

    assert login_calls == []
    assert client._next_retry_time is None
    assert client.session is session
    assert session.closed is False
    assert session.close_calls == 0


def test_control_is_not_retried_after_session_recovery(client_module, monkeypatch):
    client = make_client(client_module, pgm_code="1234")
    old_session = FakeSession()
    client.session = old_session
    login_calls = 0

    async def fake_login():
        nonlocal login_calls
        login_calls += 1
        client.session = FakeSession()

    monkeypatch.setattr(client, "login", fake_login)
    calls = set_http_responses(
        monkeypatch,
        client,
        [
            (
                401,
                json.dumps(
                    {
                        "http-code": 401,
                        "errors": [{"code": "USER.SESSION.EXPIRED"}],
                    }
                ),
            )
        ],
    )

    with pytest.raises(client_module.JablotronSessionError, match="not retried"):
        asyncio.run(client.control_pgm("6", 1, retry_on_relogin=False))

    assert login_calls == 1
    assert len(calls) == 1
    assert old_session.closed is True
    assert client._next_retry_time is None


# ===== async_close() and serialization =====


def test_async_close_logs_out_closes_session_and_is_idempotent(
    client_module, monkeypatch
):
    client = make_client(client_module)
    session = FakeSession()
    client.session = session
    calls = set_http_responses(monkeypatch, client, [(200, "{}")])

    asyncio.run(client.async_close())

    assert len(calls) == 1
    call = calls[0]
    assert call["method"] == "POST"
    assert call["url"] == client_module.API_LOGOUT_URL
    assert call["data"] == "system=HomeAssistant"
    assert call["raise_http_errors"] is False
    assert session.closed is True
    assert session.close_calls == 1
    assert client.session is None

    asyncio.run(client.async_close())

    assert len(calls) == 1
    assert session.close_calls == 1


def test_async_close_skips_logout_without_cookies_and_ignores_logout_errors(
    client_module, monkeypatch
):
    client = make_client(client_module)
    session = FakeSession(cookies=())
    client.session = session
    calls = set_http_responses(monkeypatch, client, [])

    asyncio.run(client.async_close())

    assert calls == []
    assert session.closed is True
    assert client.session is None

    failing_session = FakeSession()
    client.session = failing_session
    set_http_responses(
        monkeypatch,
        client,
        [client_module.JablotronNetworkError("offline")],
    )

    asyncio.run(client.async_close())

    assert failing_session.closed is True
    assert client.session is None


def test_concurrent_calls_are_serialized_by_client_lock(client_module, monkeypatch):
    async def scenario():
        client = make_client(client_module)
        client.session = FakeSession()
        first_entered = asyncio.Event()
        release_first = asyncio.Event()
        call_count = 0
        in_flight = 0
        max_in_flight = 0

        async def fake_http(
            method,
            url,
            headers=None,
            data=None,
            timeout=None,
            *,
            raise_http_errors=True,
        ):
            nonlocal call_count, in_flight, max_in_flight
            call_count += 1
            current_call = call_count
            in_flight += 1
            max_in_flight = max(max_in_flight, in_flight)
            try:
                if current_call == 1:
                    first_entered.set()
                    await release_first.wait()
                if url == client_module.API_DATA_UPDATE_URL:
                    return 200, json.dumps(_data_update_payload())
                if url == client_module.API_THERMO_DEVICES_URL:
                    return 200, json.dumps({"status": True, "data": {"states": []}})
                raise AssertionError(f"Unexpected URL: {url}")
            finally:
                in_flight -= 1

        monkeypatch.setattr(client, "_http_request", fake_http)

        first = asyncio.create_task(client.get_status())
        await asyncio.wait_for(first_entered.wait(), timeout=2)
        second = asyncio.create_task(client.get_status())
        await asyncio.sleep(0)
        assert call_count == 1
        assert not second.done()

        release_first.set()
        results = await asyncio.gather(first, second)

        assert call_count == 4
        assert max_in_flight == 1
        assert all(result["sekce"]["0"]["stav"] == 0 for result in results)

    asyncio.run(asyncio.wait_for(scenario(), timeout=5))
