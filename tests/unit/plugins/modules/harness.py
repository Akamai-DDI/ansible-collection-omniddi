# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0
"""Runs a module's main() in-process against a scripted fake OmniDDI client."""

from __future__ import annotations

import contextlib
import json
import re

from ansible.module_utils import basic
from ansible.module_utils.common.text.converters import to_bytes

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils import common
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.client import WriteResult
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import OmniDDIError
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.lifecycle import Lifecycle
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.transport import Deadline

CONNECTION = {"endpoint": "https://omniddi.test", "username": "automation@example.test", "password": "test-only",
              "session_cache": False}


class ModuleExit(Exception):
    def __init__(self, result):
        super().__init__(result)
        self.result = result


class ModuleFail(Exception):
    def __init__(self, result):
        super().__init__(result)
        self.result = result


class FakeClient:
    """Answers GraphQL by operation name and REST by (method, path); records every call.

    Register answers with on_query(operation_name, data_or_callable), on_get(path, body_or_callable) and
    on_write(method, path, body_or_callable[, status]). A callable receives the variables or body; raising an
    OmniDDIError from it simulates a server error.
    """

    def __init__(self):
        self.queries = {}
        self.gets = {}
        self.writes = {}
        self.calls = []
        self.accepted_writes = []
        self.network_space_id = 1
        self.deadline = Deadline(5)

    def on_query(self, operation, answer):
        self.queries[operation] = answer

    def on_get(self, path, answer):
        self.gets[path] = answer

    def on_write(self, method, path, answer=None, status=200):
        self.writes[(method, path)] = (answer, status)

    def writes_made(self, method=None):
        return [call for call in self.calls if call[0] == "write" and (method is None or call[1] == method)]

    @staticmethod
    def _answer(answer, argument):
        if callable(answer):
            return answer(argument)
        if isinstance(answer, OmniDDIError):
            raise answer
        return json.loads(json.dumps(answer))

    def query(self, text, variables=None):
        match = re.search(r"(?:query|mutation)\s+(\w+)", text)
        name = match.group(1) if match else text
        self.calls.append(("query", name, variables))
        if name not in self.queries:
            raise AssertionError("unexpected GraphQL operation %s with %s" % (name, variables))
        return self._answer(self.queries[name], variables or {})

    def paginate(self, text, field, variables=None, **kwargs):
        data = self.query(text, variables).get(field) or {}
        return data.get("items") or []

    def get(self, path, query=None):
        self.calls.append(("get", path, query))
        if path not in self.gets:
            raise AssertionError("unexpected GET %s %s" % (path, query))
        return self._answer(self.gets[path], query)

    def write(self, method, path, body=None):
        self.calls.append(("write", method, path, body))
        if (method, path) not in self.writes:
            raise AssertionError("unexpected %s %s %s" % (method, path, body))
        answer, status = self.writes[(method, path)]
        data = self._answer(answer, body) if answer is not None else None
        result = WriteResult(status, data, "req-test", method, path)
        self.accepted_writes.append(result.summary())
        return result

    def await_write(self, result, tolerate_no_tasks=False):
        self.calls.append(("await_write", result.correlation_id if result else None))
        return None

    def await_approval(self, request_id):
        self.calls.append(("await_approval", request_id))
        return {"id": request_id, "status": "applied"}

    def find_pending_requests(self, action_type, match):
        return []

    def find_recently_applied(self, action_type, within, match):
        return None


class ModuleRunner:
    def __init__(self, monkeypatch, client):
        self._monkeypatch = monkeypatch
        self.client = client
        monkeypatch.setattr(common.OmniDDIModule, "client", property(lambda self: client))
        monkeypatch.setattr(common.OmniDDIModule, "accepted_writes", lambda self: list(client.accepted_writes))
        monkeypatch.setattr(common.OmniDDIModule, "lifecycle",
                            lambda self: Lifecycle(client, self.params.get("approval_mode") or "fail", self.warn))
        monkeypatch.setattr(basic.AnsibleModule, "exit_json", _exit)
        monkeypatch.setattr(basic.AnsibleModule, "fail_json", _fail)

    def __call__(self, module, args, check_mode=False, diff=False, expect_fail=False):
        params = dict(CONNECTION)
        params.update(args)
        params["_ansible_check_mode"] = check_mode
        params["_ansible_diff"] = diff
        try:
            with _module_args(self._monkeypatch, params):
                module.main()
        except ModuleExit as done:
            if expect_fail:
                raise AssertionError("module succeeded: %s" % done.result)
            return done.result
        except ModuleFail as failed:
            if not expect_fail:
                raise AssertionError("module failed: %s" % failed.result.get("msg"))
            return failed.result
        raise AssertionError("module returned without exit_json or fail_json")


def _exit(self, **result):
    result.setdefault("changed", False)
    raise ModuleExit(result)


def _fail(self, msg, **result):
    result["msg"] = msg
    raise ModuleFail(result)


@contextlib.contextmanager
def _module_args(monkeypatch, params):
    try:
        from ansible.module_utils.testing import patch_module_args
    except ImportError:
        patch_module_args = None
    if patch_module_args is not None:
        with patch_module_args(params):
            yield
        return
    monkeypatch.setattr(basic, "_ANSIBLE_ARGS", to_bytes(json.dumps({"ANSIBLE_MODULE_ARGS": params})))
    yield
