"""Tests for the MyJABLOTRON v2.2 payload adapter."""
from __future__ import annotations

from datetime import datetime

import pytest

_MISSING = object()


def _block(data_type: str, *segments: dict) -> dict:
    return {"data_type": data_type, "data": {"segments": list(segments)}}


def _payload(
    *,
    service_id: object = "12345",
    data: list[dict] | None = None,
    service_information: object = _MISSING,
) -> dict:
    entry: dict = {"service_id": service_id, "data": data or []}
    if service_information is not _MISSING:
        entry["service_information"] = service_information
    return {"status": True, "data": {"service_data": [entry]}}


@pytest.mark.parametrize(
    ("api_state", "expected"),
    [
        ("unset", 0),
        ("set", 1),
        ("partialSet", 1),
        ("unknown", None),
        ("partial", None),
        ("", None),
        (None, None),
        (_MISSING, None),
    ],
)
def test_section_and_pgm_state_mapping(adapter, api_state, expected):
    section = {"segment_id": "STATE_1", "segment_name": "Home"}
    pgm = {"segment_id": "PGM_1", "segment_name": "Light"}
    if api_state is not _MISSING:
        section["segment_state"] = api_state
        pgm["segment_state"] = api_state

    payload = _payload(data=[_block("section", section), _block("pgm", pgm)])
    result = adapter.adapt_data_update(payload, service_id="12345")

    assert result["sekce"]["0"]["stav"] == expected
    assert result["pgm"]["0"]["stav"] == expected


def test_section_and_pgm_output_fields(adapter):
    payload = _payload(
        data=[
            _block(
                "section",
                {
                    "segment_id": "STATE_5",
                    "segment_state": "set",
                    "segment_name": "Garage",
                },
            ),
            _block(
                "pgm",
                {
                    "segment_id": "PGM_7",
                    "segment_state": "unset",
                    "segment_name": "Light",
                    "reaction": "pgorPulse",
                },
            ),
        ]
    )
    result = adapter.adapt_data_update(payload, service_id="12345")

    assert result["sekce"]["4"] == {
        "stav": 1,
        "nazev": "Garage",
        "stateName": "STATE_5",
        "active": 1,
    }
    assert result["pgm"]["6"] == {
        "stav": 0,
        "nazev": "Light",
        "stateName": "PGM_7",
        "reaction": "pgorSwitchOnOff",
    }


def test_adapt_data_update_always_returns_all_legacy_keys(adapter):
    result = adapter.adapt_data_update(_payload(data=[]), service_id="12345")

    assert set(result) == {
        "status",
        "sekce",
        "pgm",
        "teplomery",
        "pir",
        "permissions",
        "timeStamp",
    }
    assert result["status"] == 200
    assert isinstance(result["timeStamp"], int)
    for key in ("sekce", "pgm", "teplomery", "pir", "permissions"):
        assert result[key] == {}


@pytest.mark.parametrize("stored_service_id", ["12345", 12345])
def test_service_id_matches_exactly_as_string_or_int(adapter, stored_service_id):
    payload = {
        "status": True,
        "data": {
            "service_data": [
                {
                    "service_id": stored_service_id,
                    "data": [
                        _block(
                            "section",
                            {
                                "segment_id": "STATE_1",
                                "segment_state": "unset",
                                "segment_name": "Home",
                            },
                        )
                    ],
                }
            ]
        },
    }

    result = adapter.adapt_data_update(payload, service_id="12345")

    assert result["sekce"]["0"]["stav"] == 0
    assert result["sekce"]["0"]["stateName"] == "STATE_1"


def test_service_id_has_no_fallback_to_another_service(adapter):
    payload = {
        "status": True,
        "data": {
            "service_data": [
                {
                    "service_id": "111",
                    "data": [
                        _block(
                            "section",
                            {
                                "segment_id": "STATE_1",
                                "segment_state": "set",
                                "segment_name": "Wrong service",
                            },
                        )
                    ],
                },
                {"service_id": "222", "data": []},
            ]
        },
    }

    with pytest.raises(ValueError, match="999"):
        adapter.adapt_data_update(payload, service_id="999")


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        "not a dict",
        {},
        {"data": {}},
        {"data": None},
        {"data": {"service_data": []}},
        {"data": {"service_data": None}},
        {"data": {"service_data": "not-a-list"}},
        {"data": {"service_data": {"service_id": "12345"}}},
        {"data": {"service_data": [None, "bad", 42]}},
        {"data": {"service_data": [{"service_id": None, "data": []}]}},
        {"data": {"service_data": [{"data": []}]}},
    ],
)
def test_missing_empty_or_malformed_service_data_raises_value_error(adapter, payload):
    with pytest.raises(ValueError):
        adapter.adapt_data_update(payload, service_id="12345")


def _pgm_permissions(
    adapter,
    *,
    service_information=_MISSING,
    controllable=True,
    has_pgm_code=True,
) -> dict:
    segment = {
        "segment_id": "PGM_7",
        "segment_state": "unset",
        "segment_name": "Light",
    }
    if controllable is not _MISSING:
        segment["segment_is_controllable"] = controllable
    payload = _payload(
        data=[_block("pgm", segment)],
        service_information=service_information,
    )
    result = adapter.adapt_data_update(
        payload, service_id="12345", has_pgm_code=has_pgm_code
    )
    return result["permissions"]


@pytest.mark.parametrize(
    "service_information",
    [
        _MISSING,
        None,
        "not-a-dict",
        [],
        0,
        {},
        {"service_permissions": {"controls_pgs": True}},
        {"service_readonly": False},
        {"service_readonly": False, "service_permissions": None},
        {"service_readonly": False, "service_permissions": "yes"},
        {"service_readonly": False, "service_permissions": {}},
        {"service_readonly": True, "service_permissions": {"controls_pgs": True}},
        {"service_readonly": 1, "service_permissions": {"controls_pgs": True}},
        {"service_readonly": "false", "service_permissions": {"controls_pgs": True}},
        {"service_readonly": None, "service_permissions": {"controls_pgs": True}},
        {"service_readonly": False, "service_permissions": {"controls_pgs": False}},
        {"service_readonly": False, "service_permissions": {"controls_pgs": 0}},
        {"service_readonly": False, "service_permissions": {"controls_pgs": "true"}},
        {"service_readonly": False, "service_permissions": {"controls_pgs": 2}},
        {"service_readonly": False, "service_permissions": {"controls_pgs": None}},
    ],
)
def test_pgm_permissions_deny_by_default_when_service_info_missing_or_malformed(
    adapter, service_information
):
    permissions = _pgm_permissions(adapter, service_information=service_information)
    assert permissions == {}


@pytest.mark.parametrize("controllable", [False, None, "true", _MISSING])
def test_pgm_permissions_deny_without_explicit_segment_controllable_true(
    adapter, controllable
):
    service_info = {
        "service_readonly": False,
        "service_permissions": {"controls_pgs": True},
    }
    permissions = _pgm_permissions(
        adapter, service_information=service_info, controllable=controllable
    )
    assert permissions == {}


def test_pgm_permissions_deny_without_pgm_code(adapter):
    service_info = {
        "service_readonly": False,
        "service_permissions": {"controls_pgs": True},
    }
    permissions = _pgm_permissions(
        adapter,
        service_information=service_info,
        controllable=True,
        has_pgm_code=False,
    )
    assert permissions == {}


@pytest.mark.parametrize(
    "service_info",
    [
        {"service_readonly": False, "service_permissions": {"controls_pgs": True}},
        {"service_readonly": 0, "service_permissions": {"controls_pgs": 1}},
    ],
)
def test_pgm_permissions_only_for_explicit_valid_flags_and_pgm_code(
    adapter, service_info
):
    permissions = _pgm_permissions(
        adapter,
        service_information=service_info,
        controllable=True,
        has_pgm_code=True,
    )
    assert permissions == {"PGM_7": 1}


def test_pgm_permissions_only_granted_to_controllable_segment(adapter):
    service_info = {
        "service_readonly": False,
        "service_permissions": {"controls_pgs": True},
    }
    payload = _payload(
        data=[
            _block(
                "pgm",
                {
                    "segment_id": "PGM_1",
                    "segment_state": "unset",
                    "segment_name": "Controllable",
                    "segment_is_controllable": True,
                },
                {
                    "segment_id": "PGM_2",
                    "segment_state": "unset",
                    "segment_name": "Read-only",
                    "segment_is_controllable": False,
                },
            )
        ],
        service_information=service_info,
    )

    result = adapter.adapt_data_update(
        payload, service_id="12345", has_pgm_code=True
    )

    assert result["permissions"] == {"PGM_1": 1}


def test_thermometer_and_thermostat_legacy_key_mapping(adapter):
    payload = _payload(
        data=[
            _block(
                "thermometer",
                {
                    "segment_id": "THERMOMETER_40",
                    "segment_name": "Outside",
                    "segment_informations": [{"value": 1.5}],
                    "segment_informations_time": 1700000000,
                },
                {
                    "segment_id": "THERMOMETER_1",
                    "segment_informations": [{"value": "2.25"}],
                },
            ),
            _block(
                "thermostat",
                {
                    "segment_id": "THERMOSTAT_1",
                    "segment_informations": [{"value": 21}],
                },
            ),
        ]
    )

    result = adapter.adapt_data_update(payload, service_id="12345")

    assert result["teplomery"]["040"] == {
        "value": 1.5,
        "stateName": "THERMOMETER_40",
        "ts": 1700000000,
    }
    assert result["teplomery"]["001"] == {
        "value": 2.25,
        "stateName": "THERMOMETER_1",
    }
    assert result["teplomery"]["t001"] == {
        "value": 21.0,
        "stateName": "THERMOSTAT_1",
    }


def test_live_thermo_value_preferred_over_stale_cached_value(adapter):
    payload = _payload(
        data=[
            _block(
                "thermometer",
                {
                    "segment_id": "THERMOMETER_40",
                    "segment_db_id": 6790417,
                    "segment_informations": [{"value": 1.3}],
                    "segment_informations_time": 111,
                },
            )
        ]
    )
    thermo_payload = {
        "status": True,
        "data": {
            "states": [
                {
                    "object-device-id": "THM-6790417",
                    "temperature": 28,
                    "last-temperature-time": "2026-09-08T15:51:03+02:00",
                },
                "not-a-dict",
                {"object-device-id": "bad", "temperature": 5},
                {"object-device-id": "THM-abc", "temperature": 5},
                {"object-device-id": "THM-123", "temperature": "hot"},
            ]
        },
    }

    result = adapter.adapt_data_update(
        payload, service_id="12345", thermo_payload=thermo_payload
    )

    expected_ts = int(
        datetime.fromisoformat("2026-09-08T15:51:03+02:00").timestamp()
    )
    assert result["teplomery"]["040"] == {
        "value": 28.0,
        "stateName": "THERMOMETER_40",
        "ts": expected_ts,
    }


def test_unknown_only_thermometer_is_omitted_and_cached_fallback_used(adapter):
    payload = _payload(
        data=[
            _block(
                "thermometer",
                {
                    "segment_id": "THERMOMETER_40",
                    "segment_db_id": 100,
                    "segment_informations": [{"value": "unknown"}],
                },
                {
                    "segment_id": "THERMOMETER_41",
                    "segment_db_id": 101,
                    "segment_informations": [{"value": "unknown"}],
                },
                {
                    "segment_id": "THERMOMETER_42",
                    "segment_db_id": 102,
                    "segment_informations": [{"value": "3.5"}],
                    "segment_informations_time": 222,
                },
            )
        ]
    )
    thermo_payload = {
        "data": {
            "states": [
                {
                    "object-device-id": "THM-101",
                    "temperature": 12.5,
                    "last-temperature-time": "not-a-timestamp",
                }
            ]
        }
    }

    result = adapter.adapt_data_update(
        payload, service_id="12345", thermo_payload=thermo_payload
    )

    assert "040" not in result["teplomery"]
    assert result["teplomery"]["041"] == {
        "value": 12.5,
        "stateName": "THERMOMETER_41",
    }
    assert result["teplomery"]["042"] == {
        "value": 3.5,
        "stateName": "THERMOMETER_42",
        "ts": 222,
    }


def test_thermometer_with_only_unknown_is_omitted(adapter):
    payload = _payload(
        data=[
            _block(
                "thermometer",
                {
                    "segment_id": "THERMOMETER_40",
                    "segment_informations": [{"value": "unknown"}],
                },
            )
        ]
    )

    result = adapter.adapt_data_update(payload, service_id="12345")

    assert result["teplomery"] == {}


def test_pgm_reaction_is_hardcoded_to_switch_on_off(adapter):
    payload = _payload(
        data=[
            _block(
                "pgm",
                {
                    "segment_id": "PGM_7",
                    "segment_state": "unset",
                    "segment_name": "Gate",
                    "reaction": "pgorPulse",
                },
            )
        ]
    )

    result = adapter.adapt_data_update(payload, service_id="12345")

    assert result["pgm"]["6"]["reaction"] == "pgorSwitchOnOff"


@pytest.mark.parametrize("requested_status", [0, 1])
def test_adapt_control_response_echoes_requested_status(adapter, requested_status):
    result = adapter.adapt_control_response(requested_status)

    assert result["result"] == requested_status
    assert isinstance(result["ts"], int)
