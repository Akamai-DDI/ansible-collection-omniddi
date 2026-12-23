# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0
"""Write lifecycle shared by every resource module: approvals, adoption, recovery and task convergence."""

from __future__ import annotations

import ipaddress
import json
import re

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.client import RECENT_APPLIED_WINDOW
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import (
    ApprovalRequiredError,
    ApprovalUntrackedError,
    NotFoundError,
    OmniDDIError,
    OperationTimeout,
    PendingChangeError,
    is_ambiguous,
    is_duplicate,
    is_not_found,
)

_HEX_PAIRS = re.compile(r"^[0-9a-f]{2}(?:[:-][0-9a-f]{2})+$")


class WriteSpec:
    def __init__(self, method, path, body=None, action_type=None, match=None, recover=None, precheck=None,
                 recover_on_duplicate=False, op=None):
        self.method = method
        self.path = path
        self.body = body
        self.action_type = action_type
        self.match = match
        self.recover = recover
        self.precheck = precheck
        self.recover_on_duplicate = recover_on_duplicate
        self.op = op or {"POST": "create", "DELETE": "delete"}.get(method, "update")


class Outcome:
    def __init__(self, result=None, approval_request_id=None, recovered_id=None, adopted=False, warnings=None):
        self.result = result
        self.approval_request_id = approval_request_id
        self.recovered_id = recovered_id
        self.adopted = adopted
        self.warnings = warnings or []

    def resolve_id(self, lookup=None, *keys):
        if self.recovered_id:
            return self.recovered_id
        if self.result is not None:
            found = self.result.int_field(*keys) if keys else None
            if found:
                return found
        if lookup is not None:
            found = lookup()
            if found:
                return found
            raise OmniDDIError("OmniDDI accepted the request but the object id could not be resolved")
        raise OmniDDIError("OmniDDI accepted the request but returned no object id")


def _canonical_leaf(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(float(value)).rstrip("0").rstrip(".") if isinstance(value, float) else str(value)
    text = str(value).strip().lower()
    if text.endswith(".") and text != ".":
        text = text[:-1]
    try:
        return str(ipaddress.ip_address(text))
    except ValueError:
        pass
    if "/" in text:
        try:
            return str(ipaddress.ip_interface(text))
        except ValueError:
            pass
    if _HEX_PAIRS.match(text):
        return text.replace("-", ":")
    return text


def _is_leaf(value):
    return not isinstance(value, (dict, list))


def values_agree(have, want):
    if have is None or want is None:
        return True
    if isinstance(have, dict) and isinstance(want, dict):
        return payload_agrees(have, want)
    have_list = have if isinstance(have, list) else [have]
    want_list = want if isinstance(want, list) else [want]
    have_leaves = all(_is_leaf(item) for item in have_list)
    want_leaves = all(_is_leaf(item) for item in want_list)
    if have_leaves != want_leaves:
        return True
    if len(have_list) != len(want_list):
        return False
    if have_leaves:
        return sorted(_canonical_leaf(item) for item in have_list) == sorted(
            _canonical_leaf(item) for item in want_list)
    return all(values_agree(a, b) for a, b in zip(have_list, want_list))


def payload_agrees(details, body):
    want = json.loads(json.dumps(body)) if body is not None else {}
    if not isinstance(want, dict):
        return True
    return all(values_agree(details[key], value) for key, value in want.items() if key in details)


class Lifecycle:
    def __init__(self, client, approval_mode="fail", warn=None):
        self.client = client
        self.approval_mode = approval_mode
        self._warn = warn or (lambda message: None)

    def _adoption_match(self, spec):
        if spec.op == "create":
            return lambda details: spec.match(details) and payload_agrees(details, spec.body)
        return spec.match

    def _note_change(self, entry):
        accepted = getattr(self.client, "accepted_writes", None)
        if accepted is not None:
            accepted.append(entry)

    def _await_or_fail(self, error):
        if self.approval_mode != "wait":
            raise error
        self.client.await_approval(error.request_id)
        self._note_change({"approval_request_id": error.request_id, "status": "applied"})
        self._warn("Deployment of the approved change is not confirmed: agent tasks created by an approval "
                   "cannot be tracked.")
        return Outcome(approval_request_id=error.request_id, adopted=False)

    def _resume_pending(self, spec, conflict=True):
        try:
            pending = self.client.find_pending_requests(spec.action_type, self._adoption_match(spec))
        except OmniDDIError as err:
            self._warn("Could not check for pending approval requests: %s" % err)
            return None
        if not pending:
            return None
        request_id = pending[0].get("id")
        if spec.op == "update" and conflict:
            raise PendingChangeError(request_id)
        return self._await_or_fail(ApprovalRequiredError(request_id, "an identical change is already pending"))

    def _adopt_applied(self, spec):
        try:
            applied = self.client.find_recently_applied(spec.action_type, RECENT_APPLIED_WINDOW,
                                                        self._adoption_match(spec))
        except OmniDDIError:
            return None
        if applied is None:
            return None
        if spec.recover is None:
            return Outcome(approval_request_id=applied.get("id"), adopted=True)
        try:
            found = spec.recover()
        except OmniDDIError as err:
            self._warn("Could not adopt the object from applied request %s: %s" % (applied.get("id"), err))
            return None
        return Outcome(recovered_id=found, adopted=True) if found else None

    def _recover_create(self, spec, error):
        try:
            found = spec.recover()
        except OmniDDIError:
            found = None
        if not found:
            raise error
        self._note_change({"method": spec.method, "path": spec.path, "recovered_id": found})
        return Outcome(recovered_id=found, adopted=True,
                       warnings=["Adopted an object after the create request failed (%s); its deployment is not "
                                 "confirmed." % error])

    def write(self, spec):
        if spec.action_type and spec.match:
            outcome = self._resume_pending(spec)
            if outcome is not None:
                return outcome
            if spec.op == "create":
                outcome = self._adopt_applied(spec)
                if outcome is not None:
                    return outcome
        if spec.precheck is not None:
            spec.precheck()
        try:
            return Outcome(result=self.client.write(spec.method, spec.path, spec.body))
        except ApprovalRequiredError as err:
            return self._await_or_fail(err)
        except ApprovalUntrackedError:
            if self.approval_mode == "wait" and spec.action_type and spec.match:
                outcome = self._resume_pending(spec, conflict=False)
                if outcome is not None:
                    return outcome
            raise
        except OmniDDIError as err:
            if spec.op == "create" and spec.recover is not None and (
                    is_ambiguous(err) or (spec.recover_on_duplicate and is_duplicate(err))):
                return self._recover_create(spec, err)
            raise

    def converge(self, outcome, tolerate_no_tasks=False):
        if outcome.result is None:
            return
        warning = self.client.await_write(outcome.result, tolerate_no_tasks)
        if warning:
            self._warn(warning)

    def delete(self, spec, exists):
        try:
            outcome = self.write(spec)
        except OmniDDIError as err:
            if is_not_found(err):
                return None
            raise
        self.converge(outcome, tolerate_no_tasks=True)
        if outcome.approval_request_id is None:
            self.await_gone(exists)
        return outcome

    def await_gone(self, exists):
        interval = 1.0
        deadline = self.client.deadline
        while True:
            try:
                if not exists():
                    return
            except OmniDDIError as err:
                if is_not_found(err):
                    return
                raise
            if not deadline.sleep(interval):
                raise OperationTimeout("the object to be removed")
            interval = min(interval * 2, 10.0)


def exists_by(read):
    """Wraps a read that raises or returns None when the object is gone into an exists() check."""
    def exists():
        try:
            return read() is not None
        except NotFoundError:
            return False
    return exists
