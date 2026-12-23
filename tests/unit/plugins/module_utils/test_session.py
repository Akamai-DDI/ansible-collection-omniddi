# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

import os
import stat

import pytest

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.client import Client
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import AuthError
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.session import (
    Session,
    SessionCache,
    decode_claims,
    refresh_deadline,
)
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.transport import Config
from ansible_collections.akamai_ddi.omniddi.tests.unit.plugins.module_utils.fakes import (
    ENDPOINT,
    ScriptedTransport,
    make_jwt,
    response,
)

NOW = 1_000_000.0


def config(**overrides):
    values = dict(endpoint=ENDPOINT, username="automation@example.test", password="test-only", session_cache=False)
    values.update(overrides)
    return Config(**values)


def login_ok(token, cookie="r1"):
    return response(200, {"access_token": token, "token_type": "bearer"},
                    {"Set-Cookie": "refresh_token=%s; Path=/api/v1/users; HttpOnly; Secure" % cookie})


def test_refresh_deadline_is_80_percent_of_lifetime():
    assert refresh_deadline({"iat": NOW, "exp": NOW + 100}, NOW) == NOW + 80
    assert refresh_deadline({"iat": NOW + 50, "exp": NOW + 100}, NOW) == NOW + 80
    assert refresh_deadline({}, NOW) == NOW + 240


def test_decode_claims_rejects_non_jwt():
    with pytest.raises(AuthError):
        decode_claims("not-a-token")


def test_login_sends_email_and_password_and_reuses_token():
    transport = ScriptedTransport(config())
    token = make_jwt(NOW + 600, NOW, ns=1)
    transport.add("POST", "/api/v1/users/token", login_ok(token))
    session = Session(transport, config(), clock=lambda: NOW)
    assert session.token() == token
    assert session.token() == token
    assert transport.paths() == [("POST", "/api/v1/users/token")]
    assert transport.requests[0]["body"] == {"email": "automation@example.test", "password": "test-only"}
    assert "Authorization" not in transport.requests[0]["headers"]


@pytest.mark.parametrize("body, text", [
    ({"access_token": "x", "mfa_required": True}, "MFA"),
    ({"access_token": "x", "requires_password_change": True}, "password change"),
    ({"token_type": "bearer"}, "no access token"),
])
def test_login_refusals_are_terminal(body, text):
    transport = ScriptedTransport(config())
    transport.add("POST", "/api/v1/users/token", response(200, body))
    session = Session(transport, config(), clock=lambda: NOW)
    with pytest.raises(AuthError, match=text):
        session.token()
    with pytest.raises(AuthError, match=text):
        session.token()
    assert len(transport.requests) == 1


def test_wrong_password_reports_status_and_detail_without_password():
    transport = ScriptedTransport(config())
    transport.add("POST", "/api/v1/users/token", response(401, {"detail": "Incorrect email or password"}))
    with pytest.raises(AuthError) as caught:
        Session(transport, config(), clock=lambda: NOW).token()
    assert caught.value.status == 401
    assert "Incorrect email or password" in str(caught.value)
    assert "test-only" not in str(caught.value)


def test_expiring_token_is_refreshed_with_cookie_and_rotated():
    clock = [NOW]
    transport = ScriptedTransport(config())
    first = make_jwt(NOW + 100, NOW, ns=1)
    second = make_jwt(NOW + 300, NOW + 90, ns=1)
    transport.add("POST", "/api/v1/users/token", login_ok(first, "r1"))
    transport.add("POST", "/api/v1/users/refresh", login_ok(second, "r2"))
    session = Session(transport, config(), clock=lambda: clock[0])
    session.token()
    clock[0] = NOW + 90
    assert session.token() == second
    refresh = transport.requests[1]
    assert refresh["headers"]["Cookie"] == "refresh_token=r1"
    assert refresh["body"] is None
    assert session._state.refresh == "r2"


def test_rejected_refresh_falls_back_to_login():
    clock = [NOW]
    transport = ScriptedTransport(config())
    transport.add("POST", "/api/v1/users/token", login_ok(make_jwt(NOW + 100, NOW)),
                  login_ok(make_jwt(NOW + 400, NOW + 90), "r3"))
    transport.add("POST", "/api/v1/users/refresh", response(401, {"detail": "revoked"}))
    session = Session(transport, config(), clock=lambda: clock[0])
    session.token()
    clock[0] = NOW + 90
    session.token()
    assert transport.paths() == [("POST", "/api/v1/users/token"), ("POST", "/api/v1/users/refresh"),
                                 ("POST", "/api/v1/users/token")]


def test_network_space_switch_when_token_lands_elsewhere():
    cfg = config(network_space_id=7)
    transport = ScriptedTransport(cfg)
    switched = make_jwt(NOW + 600, NOW, ns=7)
    transport.add("POST", "/api/v1/users/token", login_ok(make_jwt(NOW + 600, NOW, ns=1)))
    transport.add("POST", "/api/v1/network-spaces/switch", response(200, {"access_token": switched}))
    session = Session(transport, cfg, clock=lambda: NOW)
    assert session.token() == switched
    assert session.network_space_id == 7
    assert transport.requests[1]["body"] == {"network_space_id": 7}


def test_switch_landing_in_wrong_space_fails():
    cfg = config(network_space_id=7)
    transport = ScriptedTransport(cfg)
    transport.add("POST", "/api/v1/users/token", login_ok(make_jwt(NOW + 600, NOW, ns=1)))
    transport.add("POST", "/api/v1/network-spaces/switch", response(200, {"access_token": make_jwt(NOW + 600, ns=3)}))
    with pytest.raises(AuthError, match="landed in space 3, not 7"):
        Session(transport, cfg, clock=lambda: NOW).token()


def test_cache_file_is_private_and_reused_by_next_session(tmp_path):
    cfg = config(session_cache=True)
    token = make_jwt(NOW + 600, NOW, ns=1)
    transport = ScriptedTransport(cfg)
    transport.add("POST", "/api/v1/users/token", login_ok(token))
    cache = SessionCache(cfg, str(tmp_path / "sessions"))
    Session(transport, cfg, cache, clock=lambda: NOW).token()
    mode = stat.S_IMODE(os.stat(cache.path).st_mode)
    assert mode == 0o600
    assert "test-only" not in open(cache.path).read()
    second = ScriptedTransport(cfg)
    assert Session(second, cfg, SessionCache(cfg, str(tmp_path / "sessions")), clock=lambda: NOW).token() == token
    assert second.requests == []


def test_client_reauthenticates_once_after_401():
    cfg = config()
    transport = ScriptedTransport(cfg)
    transport.add("POST", "/api/v1/users/token", login_ok(make_jwt(NOW + 600, NOW, ns=1)))
    transport.add("POST", "/api/v1/users/refresh", login_ok(make_jwt(NOW + 900, NOW, ns=1), "r2"))
    transport.add("GET", "/api/v1/zones/1", response(401, {"detail": "expired"}), response(200, {"id": 1}))
    client = Client(cfg, transport=transport, session=Session(transport, cfg, clock=lambda: NOW))
    assert client.get("/zones/1") == {"id": 1}
    assert transport.paths().count(("GET", "/api/v1/zones/1")) == 2


@pytest.mark.parametrize("change", [{"password": "rotated"}, {"validate_certs": False}, {"proxy_url": "https://p.test"}])
def test_cache_is_not_reused_with_other_credentials_or_tls(tmp_path, change):
    cfg = config(session_cache=True)
    transport = ScriptedTransport(cfg)
    transport.add("POST", "/api/v1/users/token", login_ok(make_jwt(NOW + 600, NOW, ns=1)))
    Session(transport, cfg, SessionCache(cfg, str(tmp_path)), clock=lambda: NOW).token()
    other = config(session_cache=True, **change)
    assert SessionCache(other, str(tmp_path)).load() is None
    assert SessionCache(cfg, str(tmp_path)).load() is not None
