# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0
"""Scripted HTTP transport and token helpers for the module_utils tests."""

from __future__ import annotations

import base64
import json
from email.message import Message

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.transport import Response, Transport

ENDPOINT = "https://omniddi.test"


def make_jwt(exp, iat=None, ns=None):
    claims = {"exp": exp}
    if iat is not None:
        claims["iat"] = iat
    if ns is not None:
        claims["ns"] = ns

    def part(data):
        return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")
    return "%s.%s.sig" % (part({"alg": "HS256"}), part(claims))


def response(status, body=None, headers=None):
    message = Message()
    for name, value in (headers or {}).items():
        values = value if isinstance(value, list) else [value]
        for item in values:
            message[name] = item
    raw = body if isinstance(body, bytes) else (json.dumps(body).encode() if body is not None else b"")
    return Response(status, message, raw, "rid-%d" % status)


class ScriptedTransport(Transport):
    """Pops a scripted answer per (method, path); records requests with their headers and bodies."""

    def __init__(self, config):
        super().__init__(config, opener=object())
        self.script = {}
        self.requests = []

    def add(self, method, path, *answers):
        self.script.setdefault((method, path), []).extend(answers)

    def round_trip(self, method, url, headers=None, body=None, deadline=None):
        path = url[len(ENDPOINT):].split("?")[0]
        self.requests.append({"method": method, "path": path, "headers": dict(headers or {}),
                              "body": json.loads(body) if body else None})
        answers = self.script.get((method, path))
        if not answers:
            raise AssertionError("unexpected %s %s" % (method, path))
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def with_retry(self, operation, retry_on, deadline=None):
        attempts = 1 + (self.config.max_retries if retry_on else 0)
        result = None
        for _attempt in range(attempts):
            result = operation()
            if not retry_on or not retry_on(result, None):
                return result
        return result

    def paths(self):
        return [(item["method"], item["path"]) for item in self.requests]
