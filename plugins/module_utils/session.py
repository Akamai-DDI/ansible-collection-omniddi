# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0
"""Password sign-in, token refresh, network space switching and the per-controller session cache."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import json
import os
import time

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import AuthError, api_error_from
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.transport import retry_rate_limited

try:
    import fcntl
except ImportError:
    fcntl = None

LOGIN_PATH = "/api/v1/users/token"
REFRESH_PATH = "/api/v1/users/refresh"
SWITCH_PATH = "/api/v1/network-spaces/switch"
REFRESH_FRACTION = 0.8
FALLBACK_LIFETIME = 240
TRANSIENT_GRACE = 15
BINDING_ITERATIONS = 100000
CACHE_DIR = os.path.join(os.path.expanduser("~"), ".ansible", "omniddi", "sessions")


def decode_claims(token):
    parts = token.split(".")
    if len(parts) != 3:
        raise AuthError("the access token is not a JWT")
    payload = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        claims = json.loads(base64.urlsafe_b64decode(payload.encode("ascii")))
    except (ValueError, TypeError):
        raise AuthError("the access token claims could not be read")
    if not isinstance(claims, dict):
        raise AuthError("the access token claims could not be read")
    return claims


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def refresh_deadline(claims, now):
    expires = _number(claims.get("exp"))
    if expires is None:
        return now + FALLBACK_LIFETIME
    issued = _number(claims.get("iat"))
    start = issued if issued is not None and issued <= now else now
    return start + REFRESH_FRACTION * (expires - start)


def _refresh_cookie(response):
    for header in response.header_values("Set-Cookie"):
        first, attributes = (header.split(";", 1) + [""])[:2]
        name, value = (first.strip().split("=", 1) + [""])[:2]
        if name != "refresh_token":
            continue
        lowered = attributes.lower().replace(" ", "")
        if "max-age=0" in lowered or "max-age=-" in lowered or not value:
            return ""
        return value
    return None


def _json_body(response):
    try:
        data = json.loads(response.body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


class TokenState:
    def __init__(self, access="", refresh="", refresh_at=0.0, expires_at=0.0, space=None):
        self.access = access
        self.refresh = refresh
        self.refresh_at = refresh_at
        self.expires_at = expires_at
        self.space = space

    def to_json(self):
        return {"access": self.access, "refresh": self.refresh, "refresh_at": self.refresh_at,
                "expires_at": self.expires_at, "space": self.space}

    @classmethod
    def from_json(cls, data):
        return cls(data.get("access", ""), data.get("refresh", ""), float(data.get("refresh_at", 0)),
                   float(data.get("expires_at", 0)), data.get("space"))


class SessionCache:
    """Keeps tokens in a 0600 file, bound to the password and TLS settings, so consecutive tasks reuse one sign-in."""

    def __init__(self, config, directory=CACHE_DIR):
        material = "\n".join([config.endpoint, config.username, str(config.network_space_id or "")])
        self.path = os.path.join(directory, hashlib.sha256(material.encode("utf-8")).hexdigest() + ".json")
        self.directory = directory
        self._secret = "\n".join([config.password or "", str(config.validate_certs), config.ca_cert_pem or "",
                                  config.client_cert_pem or "", config.proxy_url or ""]).encode("utf-8")

    def _binding(self, salt):
        return hashlib.pbkdf2_hmac("sha256", self._secret, salt, BINDING_ITERATIONS).hex()

    def load(self):
        try:
            with open(self.path, "r") as handle:
                data = json.load(handle)
            binding = data["binding"]
            if not hmac.compare_digest(self._binding(bytes.fromhex(binding["salt"])), binding["digest"]):
                return None
            return TokenState.from_json(data)
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            return None

    def store(self, state):
        os.makedirs(self.directory, mode=0o700, exist_ok=True)
        temp_path = "%s.%d.tmp" % (self.path, os.getpid())
        descriptor = os.open(temp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        salt = os.urandom(16)
        data = dict(state.to_json(), binding={"salt": salt.hex(), "digest": self._binding(salt)})
        with os.fdopen(descriptor, "w") as handle:
            json.dump(data, handle)
        os.replace(temp_path, self.path)

    def clear(self):
        with contextlib.suppress(OSError):
            os.remove(self.path)

    @contextlib.contextmanager
    def locked(self):
        if fcntl is None:
            yield
            return
        os.makedirs(self.directory, mode=0o700, exist_ok=True)
        descriptor = os.open(self.path + ".lock", os.O_WRONLY | os.O_CREAT, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)


class Session:
    def __init__(self, transport, config, cache=None, clock=time.time):
        self._transport = transport
        self._config = config
        self._cache = cache
        self._clock = clock
        self._state = cache.load() if cache else None
        self._terminal = None

    @property
    def network_space_id(self):
        if self._state and self._state.space is not None:
            return self._state.space
        return self._config.network_space_id

    def _auth_call(self, path, body, headers=None, deadline=None):
        url = self._config.endpoint + path
        payload = json.dumps(body).encode("utf-8")
        return self._transport.with_retry(
            lambda: self._transport.round_trip("POST", url, headers, payload, deadline), retry_rate_limited, deadline)

    def _token_from(self, response, failure, missing):
        if response.status != 200:
            detail = api_error_from("POST", "", response.status, response.body).detail
            raise AuthError("%s with HTTP %s%s" % (failure, response.status, ": %s" % detail if detail else ""),
                            response.status)
        data = _json_body(response)
        if data is None:
            raise AuthError("%s: the response was unreadable" % failure, 200)
        if not data.get("access_token"):
            raise AuthError(missing, 200)
        return data

    def _login(self, deadline):
        response = self._auth_call(LOGIN_PATH, {"email": self._config.username, "password": self._config.password},
                                   deadline=deadline)
        if response.status == 200:
            data = _json_body(response)
            if data is None:
                raise AuthError("login returned an unreadable response", 200)
            if data.get("mfa_required"):
                raise AuthError("the account has MFA enabled, which Ansible cannot answer; use a dedicated "
                                "automation account without MFA", 200)
            if data.get("onboarding_required") or data.get("requires_password_change"):
                raise AuthError("the account requires a password change or onboarding before it can be used by "
                                "automation; complete it in OmniDDI first", 200)
        data = self._token_from(response, "login failed", "login returned no access token")
        return self._finish(data["access_token"], _refresh_cookie(response) or "", deadline)

    def _refresh(self, deadline):
        if not self._state or not self._state.refresh:
            return self._login(deadline)
        wanted = self._config.network_space_id
        body = {"network_space_id": wanted} if wanted else None
        try:
            response = self._auth_call(REFRESH_PATH, body, {"Cookie": "refresh_token=" + self._state.refresh},
                                       deadline)
        except Exception:
            self._state.refresh = ""
            raise
        if response.status in (401, 403):
            self._state.refresh = ""
            return self._login(deadline)
        data = self._token_from(response, "token refresh failed", "token refresh returned no access token")
        cookie = _refresh_cookie(response)
        return self._finish(data["access_token"], cookie if cookie is not None else "", deadline)

    def _finish(self, access, refresh, deadline):
        now = self._clock()
        claims = decode_claims(access)
        refresh_at = refresh_deadline(claims, now)
        expires_at = _number(claims.get("exp")) or refresh_at
        space = claims.get("ns")
        wanted = self._config.network_space_id
        if wanted and _number(space) != wanted:
            access, space, refresh_at, expires_at = self._switch(access, wanted, refresh_at, expires_at, deadline)
        return TokenState(access, refresh, refresh_at, expires_at, int(_number(space)) if space is not None else None)

    def _switch(self, access, wanted, refresh_at, expires_at, deadline):
        response = self._auth_call(SWITCH_PATH, {"network_space_id": wanted},
                                   {"Authorization": "Bearer " + access}, deadline)
        data = self._token_from(response, "switch to network space %s failed" % wanted,
                                "network space switch returned no access token")
        claims = decode_claims(data["access_token"])
        if _number(claims.get("ns")) != wanted:
            raise AuthError("network space switch landed in space %s, not %s" % (claims.get("ns"), wanted), 200)
        now = self._clock()
        return (data["access_token"], claims.get("ns"), min(refresh_at, refresh_deadline(claims, now)),
                min(expires_at, _number(claims.get("exp")) or expires_at))

    def _usable(self):
        return self._state is not None and self._state.access and self._clock() < self._state.refresh_at

    def token(self, deadline=None):
        if self._usable():
            return self._state.access
        with self._cache.locked() if self._cache else contextlib.nullcontext():
            if self._cache:
                cached = self._cache.load()
                if cached is not None:
                    self._state = cached
            if self._usable():
                return self._state.access
            return self._renew(deadline)

    def _renew(self, deadline):
        if self._terminal is not None:
            raise self._terminal
        previous = self._state
        try:
            self._state = self._refresh(deadline)
        except AuthError as err:
            if err.terminal:
                self._terminal = err
                self._drop()
                raise
            if previous and previous.access and err.transient and self._clock() < previous.expires_at:
                previous.refresh_at = min(self._clock() + TRANSIENT_GRACE, previous.expires_at)
                self._state = previous
                return previous.access
            self._drop()
            raise
        except Exception:
            self._drop()
            raise
        if self._cache:
            self._cache.store(self._state)
        return self._state.access

    def _drop(self):
        self._state = None
        if self._cache:
            self._cache.clear()

    def reauthenticate(self, rejected, deadline=None):
        with self._cache.locked() if self._cache else contextlib.nullcontext():
            if self._cache:
                cached = self._cache.load()
                if cached is not None and cached.access != rejected:
                    self._state = cached
                    return
            if self._state is not None and self._state.access != rejected:
                return
            if self._state is not None:
                self._state.refresh_at = 0
            self._renew(deadline)
