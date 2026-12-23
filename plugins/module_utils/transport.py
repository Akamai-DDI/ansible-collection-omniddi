# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0
"""Connection settings and the HTTP transport with retries, size limits and no redirects."""

from __future__ import annotations

import email.utils
import ipaddress
import os
import random
import ssl
import tempfile
import time
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import (
    ConfigError,
    ResponseTooLargeError,
    TransportError,
)

REQUEST_TIMEOUT = 60
MAX_RESPONSE = 32 << 20
DEFAULT_MAX_RETRIES = 3
DEFAULT_TIMEOUT = 600
BACKOFF_MIN = 1.0
BACKOFF_MAX = 10.0
RETRY_AFTER_CAP = 30.0
COLLECTION_VERSION = "3.3.0"


class Deadline:
    """One time budget shared by every call an operation makes."""

    def __init__(self, seconds: float, clock=time.monotonic):
        self._clock = clock
        self._end = clock() + seconds

    def remaining(self) -> float:
        return self._end - self._clock()

    def expired(self) -> bool:
        return self.remaining() <= 0

    def sleep(self, seconds: float) -> bool:
        """Sleeps up to the deadline; returns False when the deadline cut the sleep short."""
        budget = self.remaining()
        if budget <= 0:
            return False
        time.sleep(min(seconds, budget))
        return seconds <= budget


class Config:
    def __init__(self, endpoint, username, password, network_space_id=None, ca_cert_pem=None, client_cert_pem=None,
                 client_key_pem=None, proxy_url=None, validate_certs=True, max_retries=DEFAULT_MAX_RETRIES,
                 timeout=DEFAULT_TIMEOUT, session_cache=True, user_agent_suffix=""):
        self.endpoint = (endpoint or "").strip().rstrip("/")
        self.username = username or ""
        self.password = password or ""
        self.network_space_id = network_space_id
        self.ca_cert_pem = ca_cert_pem
        self.client_cert_pem = client_cert_pem
        self.client_key_pem = client_key_pem
        self.proxy_url = proxy_url
        self.validate_certs = validate_certs
        self.max_retries = max_retries
        self.timeout = timeout
        self.session_cache = session_cache
        self.user_agent = ("ansible-collection-omniddi/%s %s" % (COLLECTION_VERSION, user_agent_suffix)).strip()

    def __repr__(self):
        return "Config(endpoint=%s, network_space_id=%s)" % (self.endpoint, self.network_space_id)

    def validate(self):
        base = urlparse(self.endpoint)
        if base.scheme not in ("http", "https") or not base.hostname:
            raise ConfigError("endpoint must be an absolute http or https URL")
        if base.query or base.fragment:
            raise ConfigError("endpoint must not contain a query string or fragment")
        if base.scheme == "http" and not _is_loopback(base.hostname):
            raise ConfigError("endpoint must use https unless it points at localhost")
        if not self.username:
            raise ConfigError("a username is required")
        if any(char.isspace() or ord(char) < 32 for char in self.username):
            raise ConfigError("username contains whitespace or control characters; remove any trailing newline")
        if not self.password:
            raise ConfigError("a password is required")
        if self.network_space_id is not None and self.network_space_id < 1:
            raise ConfigError("network_space_id must be a positive integer")
        if bool(self.client_cert_pem) != bool(self.client_key_pem):
            raise ConfigError("client_cert_pem and client_key_pem must be set together")
        if self.proxy_url and not urlparse(self.proxy_url).hostname:
            raise ConfigError("proxy_url must be an absolute URL")
        if self.proxy_url and base.scheme == "http":
            raise ConfigError("proxy_url needs an https endpoint; the password would reach the proxy in clear text")
        if not 0 <= self.max_retries <= 10:
            raise ConfigError("max_retries must be between 0 and 10")
        if self.timeout <= 0:
            raise ConfigError("timeout must be greater than zero")


def _is_loopback(host):
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class Response:
    def __init__(self, status, headers, body, request_id):
        self.status = status
        self.headers = headers
        self.body = body
        self.request_id = request_id

    def header_values(self, name):
        if self.headers is None:
            return []
        return self.headers.get_all(name) or []


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _ssl_context(config):
    context = ssl.create_default_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    if not config.validate_certs:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    if config.ca_cert_pem:
        try:
            context.load_verify_locations(cadata=config.ca_cert_pem)
        except (ssl.SSLError, ValueError):
            raise ConfigError("ca_cert_pem contains no valid PEM certificate")
    if config.client_cert_pem:
        _load_client_pair(context, config.client_cert_pem, config.client_key_pem)
    return context


def _load_client_pair(context, cert_pem, key_pem):
    with tempfile.TemporaryDirectory() as tmp:
        cert_path = os.path.join(tmp, "client.crt")
        key_path = os.path.join(tmp, "client.key")
        for path, content in ((cert_path, cert_pem), (key_path, key_pem)):
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w") as handle:
                handle.write(content)
        try:
            context.load_cert_chain(cert_path, key_path)
        except (ssl.SSLError, ValueError):
            raise ConfigError("client_cert_pem and client_key_pem do not form a valid key pair")


def retry_after_seconds(value, now=None):
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        parsed = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    current = now if now is not None else time.time()
    return max(parsed.timestamp() - current, 0.0)


def backoff_delay(attempt, retry_after=None, rand=random.random):
    delay = min(BACKOFF_MIN * (2 ** attempt), BACKOFF_MAX)
    delay = delay / 2 + rand() * delay / 2
    if retry_after is not None:
        delay = max(delay, min(retry_after, RETRY_AFTER_CAP))
    return delay


def retry_transient(response, error):
    if error is not None:
        return isinstance(error, TransportError)
    return response.status == 429 or (response.status >= 500 and response.status not in (501, 505))


def retry_rate_limited(response, error):
    return error is None and response.status == 429


class Transport:
    def __init__(self, config, opener=None):
        self.config = config
        if opener is None:
            handlers = [_NoRedirect(), HTTPSHandler(context=_ssl_context(config))]
            if config.proxy_url:
                handlers.append(ProxyHandler({"http": config.proxy_url, "https": config.proxy_url}))
            elif urlparse(config.endpoint).scheme == "http":
                handlers.append(ProxyHandler({}))
            opener = build_opener(*handlers)
        self._opener = opener

    def round_trip(self, method, url, headers=None, body=None, deadline=None):
        request_id = str(uuid.uuid4())
        all_headers = {"X-Request-ID": request_id, "User-Agent": self.config.user_agent, "Accept": "application/json"}
        if body is not None:
            all_headers["Content-Type"] = "application/json"
        all_headers.update(headers or {})
        request = Request(url, data=body, headers=all_headers, method=method)
        timeout = REQUEST_TIMEOUT
        if deadline is not None:
            timeout = max(min(REQUEST_TIMEOUT, deadline.remaining()), 1)
        path = urlparse(url).path
        try:
            handle = self._opener.open(request, timeout=timeout)
        except HTTPError as err:
            handle = err
        except (URLError, OSError, ssl.SSLError) as err:
            reason = getattr(err, "reason", err)
            raise TransportError("%s %s failed: %s [X-Request-ID %s]" % (method, path, reason, request_id))
        try:
            data = handle.read(MAX_RESPONSE + 1) if handle.fp is not None else b""
        except (OSError, ssl.SSLError) as err:
            raise TransportError("%s %s failed: %s [X-Request-ID %s]" % (method, path, err, request_id))
        finally:
            handle.close()
        if len(data) > MAX_RESPONSE:
            raise ResponseTooLargeError(
                "%s %s: response exceeds %d bytes [X-Request-ID %s]" % (method, path, MAX_RESPONSE, request_id))
        return Response(handle.getcode() or handle.code, handle.headers, data, request_id)

    def with_retry(self, operation, retry_on, deadline=None):
        attempts = 1 + (self.config.max_retries if retry_on else 0)
        response = None
        for attempt in range(attempts):
            error = None
            try:
                response = operation()
            except TransportError as err:
                error = err
            if attempt == attempts - 1 or not retry_on or not retry_on(response, error):
                if error is not None:
                    raise error
                return response
            retry_after = retry_after_seconds(response.headers.get("Retry-After")) if error is None else None
            delay = backoff_delay(attempt, retry_after)
            if deadline is not None and not deadline.sleep(delay):
                if error is not None:
                    raise error
                return response
            if deadline is None:
                time.sleep(delay)
        return response
