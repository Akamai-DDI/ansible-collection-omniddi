# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0
"""Error types raised by the OmniDDI client and the messages shown for them."""

from __future__ import annotations

import json
import re

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.sanitize import sanitize_text

_DUPLICATE = re.compile(r"(?i)already exists?|duplicate|already in use|must be unique")
_HTTP_REASONS = {
    400: "Bad Request", 401: "Unauthorized", 403: "Forbidden", 404: "Not Found", 405: "Method Not Allowed",
    408: "Request Timeout", 409: "Conflict", 422: "Unprocessable Entity", 429: "Too Many Requests",
    500: "Internal Server Error", 502: "Bad Gateway", 503: "Service Unavailable", 504: "Gateway Timeout",
}


class OmniDDIError(Exception):
    """Base class for every error the collection raises."""


class ConfigError(OmniDDIError):
    pass


class AuthError(OmniDDIError):
    def __init__(self, message, status=0):
        super().__init__(message)
        self.status = status

    @property
    def terminal(self):
        return self.status in (200, 401, 403)

    @property
    def transient(self):
        return self.status == 0 or self.status >= 500 or self.status in (408, 429)


class TransportError(OmniDDIError):
    pass


class ResponseTooLargeError(OmniDDIError):
    pass


class APIError(OmniDDIError):
    def __init__(self, status, method, path, detail="", code="", request_id="", structured=False, location_host=""):
        self.status = status
        self.method = method
        self.path = path
        self.detail = detail
        self.code = code
        self.request_id = request_id
        self.structured = structured
        self.location_host = location_host
        text = "%s %s returned HTTP %s" % (method, path, status)
        if detail:
            text += ": %s" % detail
        if code:
            text += " (code %s)" % code
        if request_id:
            text += " [X-Request-ID %s]" % request_id
        super().__init__(text)


class GraphQLError(OmniDDIError):
    def __init__(self, items, request_id=""):
        self.items = items
        self.request_id = request_id
        text = "graphql: " + "; ".join(item.get("message", "") for item in items)
        if request_id:
            text += " [X-Request-ID %s]" % request_id
        super().__init__(text)

    def has_code(self, code):
        return any(item.get("code") == code for item in self.items)


class ApprovalRequiredError(OmniDDIError):
    def __init__(self, request_id, detail="", request_header_id=""):
        self.request_id = request_id
        self.detail = detail
        self.request_header_id = request_header_id
        super().__init__("approval required (request %s)" % request_id)


class ApprovalUntrackedError(OmniDDIError):
    def __init__(self, detail=""):
        self.detail = detail
        super().__init__("approval required but no request id was returned")


class ApprovalRejectedError(OmniDDIError):
    def __init__(self, request_id, status):
        self.request_id = request_id
        super().__init__('approval request %s ended as "%s"' % (request_id, status))


class PendingChangeError(OmniDDIError):
    def __init__(self, request_id):
        self.request_id = request_id
        super().__init__("another change to this object is pending approval (request %s)" % request_id)


class TaskFailedError(OmniDDIError):
    def __init__(self, task_id, correlation_id, logs=""):
        self.task_id = task_id
        self.correlation_id = correlation_id
        self.logs = logs
        text = "agent task %s (correlation id %s) failed" % (task_id, correlation_id)
        super().__init__(text + (": %s" % logs if logs else ""))


class NoTasksError(OmniDDIError):
    def __init__(self, correlation_id, task_ids=(), reason=""):
        self.correlation_id = correlation_id
        self.task_ids = list(task_ids)
        if self.task_ids:
            text = "agent task(s) %s not found" % ", ".join(str(item) for item in self.task_ids)
        else:
            text = "no agent tasks found for correlation id %s" % correlation_id
        super().__init__(text + (": %s" % reason if reason else ""))


class SyncTaskError(OmniDDIError):
    def __init__(self, cause):
        self.cause = cause
        super().__init__("the automatic follow-up sync did not finish: %s" % cause)


class OperationTimeout(OmniDDIError):
    def __init__(self, what, correlation_id="", request_id=None, last_status="", cause=""):
        self.correlation_id = correlation_id
        self.request_id = request_id
        text = "timed out waiting for %s" % what
        if last_status:
            text += " (last status: %s)" % last_status
        if cause:
            text += ": %s" % cause
        super().__init__(text)


class MissingTaskHandleError(OmniDDIError):
    pass


class PageOverflowError(OmniDDIError):
    pass


class InvalidTagValueError(OmniDDIError):
    pass


class UnknownTagsError(OmniDDIError):
    def __init__(self, names):
        self.names = sorted(names)
        super().__init__(
            "tag definition(s) not found: %s; create them in OmniDDI before using them" % ", ".join(self.names)
        )


class NotFoundError(OmniDDIError):
    """A lookup by natural key or id found nothing."""


def _validation_text(items):
    parts = []
    for item in items:
        if not isinstance(item, dict):
            continue
        loc = ".".join(str(part) for part in item.get("loc") or [])
        msg = item.get("msg", "")
        parts.append("%s: %s" % (loc, msg) if loc else msg)
    return "; ".join(parts)


def api_error_from(method, path, status, body, request_id="", location_host=""):
    text = body.decode("utf-8", "replace") if isinstance(body, bytes) else (body or "")
    try:
        parsed = json.loads(text) if text else None
    except ValueError:
        parsed = None
    if isinstance(parsed, dict) and ("detail" in parsed or "code" in parsed):
        detail = parsed.get("detail")
        code = sanitize_text(parsed.get("code")) if isinstance(parsed.get("code"), str) else ""
        if isinstance(detail, str):
            return APIError(status, method, path, sanitize_text(detail), code, request_id, detail != "Not Found")
        if isinstance(detail, list):
            return APIError(status, method, path, sanitize_text(_validation_text(detail)), code, request_id, True)
        if detail is not None:
            return APIError(status, method, path, sanitize_text(json.dumps(detail)), code, request_id, True)
        return APIError(status, method, path, _HTTP_REASONS.get(status, ""), code, request_id, True)
    if 300 <= status < 400:
        detail = "unexpected redirect to %s; check that the endpoint URL is exact" % (location_host or "another host")
    else:
        detail = sanitize_text(text) or _HTTP_REASONS.get(status, "")
    return APIError(status, method, path, detail, "", request_id, False, location_host)


def is_not_found(err):
    if isinstance(err, NotFoundError):
        return True
    if isinstance(err, APIError):
        return err.status == 404 and err.structured and err.method in ("GET", "DELETE") and err.path != "/graphql"
    if isinstance(err, GraphQLError):
        return err.has_code("RESOURCE_NOT_FOUND")
    return False


def is_duplicate(err):
    if not isinstance(err, APIError):
        return False
    return err.status == 409 or (err.status in (400, 422) and bool(_DUPLICATE.search(err.detail or "")))


def is_ambiguous(err):
    if isinstance(err, (TransportError, ResponseTooLargeError)):
        return True
    return isinstance(err, APIError) and err.status >= 500


def _api_hint(err):
    detail = (err.detail or "").lower()
    if err.status == 401:
        return "OmniDDI rejected the session even after signing in again; check the account is still active."
    if err.status == 400 and "network space" in detail:
        return "Check network_space_id names a network space this account can use."
    if err.status == 403 and "default network space" in detail:
        return "The account's default network space is unavailable; set network_space_id explicitly."
    if err.status == 403 and "network space" in detail:
        return "The account cannot use that network space."
    if err.status == 403:
        return "The account lacks permission for this operation."
    return ""


def user_message(err):
    if isinstance(err, PendingChangeError):
        return (
            "Another change to this object is pending approval (request %s). Approve or reject request %s "
            "in OmniDDI, then run the playbook again." % (err.request_id, err.request_id)
        )
    if isinstance(err, ApprovalRequiredError):
        text = (
            "Approval required (request %s). Approve request %s in OmniDDI, then run the playbook again. "
            "Alternatively set approval_mode=wait to wait for the approval." % (err.request_id, err.request_id)
        )
        return text + ("\n\nBackend message: %s" % err.detail if err.detail else "")
    if isinstance(err, ApprovalUntrackedError):
        return (
            "The change needs approval but OmniDDI did not return a request id, so it cannot be tracked. "
            "Approve the pending request in OmniDDI, then run the playbook again."
            + ("\n\nBackend message: %s" % err.detail if err.detail else "")
        )
    if isinstance(err, TaskFailedError):
        return "OmniDDI accepted the change but agent task %s failed (correlation id %s).\n\nTask logs: %s" % (
            err.task_id, err.correlation_id, err.logs or "(none)")
    if isinstance(err, NoTasksError):
        return (
            "OmniDDI accepted the change but no agent tasks appeared for correlation id %s, so it cannot be "
            "confirmed as applied." % err.correlation_id
        )
    if isinstance(err, OperationTimeout):
        text = str(err)
        if err.correlation_id:
            text += "\n\nCorrelation id: %s. The change may still complete in OmniDDI; check Agent Tasks." % (
                err.correlation_id)
        elif err.request_id:
            text += "\n\nApproval request id: %s. The request is still pending or unapplied in OmniDDI." % (
                err.request_id)
        return text
    if isinstance(err, APIError):
        text = "OmniDDI returned HTTP %s for %s %s." % (err.status, err.method, err.path)
        if err.detail:
            text += "\n\nBackend message: %s" % err.detail
        if err.code:
            text += "\nCode: %s" % err.code
        hint = _api_hint(err)
        if hint:
            text += "\n" + hint
        if err.request_id:
            text += "\nX-Request-ID: %s" % err.request_id
        return text
    if isinstance(err, AuthError):
        text = "Authentication failed: %s" % err
        if err.status == 401:
            text += "\nCheck the username and password, and that the account is not locked."
        elif err.status == 429:
            text += "\nOmniDDI limits sign-ins per IP address. Wait a minute and retry."
        return text
    return str(err)
