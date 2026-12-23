# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0
"""OmniDDI REST and GraphQL client: reads, writes, agent task and approval tracking."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlparse

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import (
    ApprovalRejectedError,
    ApprovalRequiredError,
    ApprovalUntrackedError,
    GraphQLError,
    MissingTaskHandleError,
    NoTasksError,
    OmniDDIError,
    OperationTimeout,
    PageOverflowError,
    SyncTaskError,
    TaskFailedError,
    api_error_from,
)
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.sanitize import sanitize_logs, sanitize_text
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.session import SessionCache, Session
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.transport import (
    Deadline,
    Transport,
    retry_transient,
)

API_PREFIX = "/api/v1"
GRAPHQL_PATH = "/graphql"
REQUEST_ID_PATTERN = re.compile(r"(?i)request\s*id:?\s*(\d+)")
TASK_POLL = (1.0, 10.0)
TASK_EMPTY_GRACE = 30.0
TASK_DONE = frozenset(("completed", "succeeded", "applied"))
TASK_FAILED = frozenset(("incomplete", "failed", "expired"))
APPROVAL_POLL = (5.0, 30.0)

TASKS_QUERY = """query AgentTasks($pagination: PaginationInput) {
  agent_tasks_pagninated(pagination: $pagination) {
    items { id status logs }
    total
    hasMore
  }
}"""

REQUESTS_QUERY = """query Requests($pagination: PaginationInput, $status: RequestStatus) {
  requestsPaginated(pagination: $pagination, status: $status) {
    items { id actionType status detailsJson submittedOn appliedOn }
    total
    hasMore
  }
}"""


def eq_filter(field, value, case_insensitive=None):
    item = {"field": field, "operator": "EQ", "value": value}
    if case_insensitive is not None:
        item["caseInsensitive"] = case_insensitive
    return item


class WriteResult:
    def __init__(self, status, body, request_id, method, path):
        self.status = status
        self.body = body
        self.request_id = request_id
        self.method = method
        self.path = path
        self.data = body if isinstance(body, dict) else {}
        self.detail = sanitize_text(self.data.get("detail")) if isinstance(self.data.get("detail"), str) else ""
        self.task_ids = [item for item in self.data.get("task_ids") or [] if isinstance(item, int)]
        self.correlation_id = self.data.get("correlation_id") or ""
        self.sync_correlation_id = self.data.get("sync_correlation_id") or ""

    def int_field(self, *keys):
        for key in keys:
            value = self.data.get(key)
            if isinstance(value, bool):
                continue
            try:
                number = int(value)
            except (TypeError, ValueError):
                continue
            if number:
                return number
        return None

    def summary(self):
        ids = {key: value for key, value in self.data.items()
               if (key == "id" or key.endswith("_id")) and isinstance(value, int) and not isinstance(value, bool)}
        item = {"method": self.method, "path": self.path, "status": self.status}
        if ids:
            item["ids"] = ids
        if self.correlation_id:
            item["correlation_id"] = self.correlation_id
        if self.task_ids:
            item["task_ids"] = list(self.task_ids)
        return item

    def require_correlation_id(self):
        if not self.correlation_id:
            raise MissingTaskHandleError(
                "%s %s was accepted but returned no correlation_id to confirm it was applied" % (self.method, self.path))


def classify_write(method, path, status, raw, request_id):
    if not 200 <= status <= 299:
        raise api_error_from(method, path, status, raw, request_id)
    try:
        body = json.loads(raw.decode("utf-8")) if raw else None
    except (ValueError, UnicodeDecodeError):
        body = None
    result = WriteResult(status, body, request_id, method, path)
    if status != 202 or result.task_ids or result.correlation_id:
        return result
    request = result.int_field("request_id")
    if request is None:
        requests = result.data.get("requests")
        if isinstance(requests, list) and requests and isinstance(requests[0], dict):
            request = WriteResult(200, requests[0], "", method, path).int_field("id")
    if request is None:
        match = REQUEST_ID_PATTERN.search(result.detail)
        request = int(match.group(1)) if match else None
    if request is not None:
        raise ApprovalRequiredError(request, result.detail, request_id)
    if "approval" in result.detail.lower():
        raise ApprovalUntrackedError(result.detail)
    return result


def task_status(task):
    return str(task.get("status") or "").strip().lower()


def task_label(correlation_id, task_ids):
    if task_ids:
        return "agent task(s) %s" % ", ".join(str(item) for item in task_ids)
    return "agent tasks for correlation id %s" % correlation_id


def parse_time(value):
    if not isinstance(value, str) or not value:
        return None
    text = value.strip().replace(" ", "T")
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _details(row):
    details = row.get("detailsJson")
    if isinstance(details, str):
        try:
            details = json.loads(details)
        except ValueError:
            details = {}
    return details if isinstance(details, dict) else {}


def _decode_json(body, what):
    try:
        return json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise OmniDDIError("decode %s: the body is not JSON (a proxy or captive portal may be in the way)" % what)


class Client:
    def __init__(self, config, transport=None, session=None, deadline=None):
        config.validate()
        self.config = config
        self.transport = transport or Transport(config)
        cache = SessionCache(config) if config.session_cache else None
        self.session = session or Session(self.transport, config, cache)
        self.deadline = deadline or Deadline(config.timeout)
        self.accepted_writes = []

    @property
    def network_space_id(self):
        return self.session.network_space_id

    def api_url(self, path, query=None):
        if not path.startswith("/"):
            path = "/" + path
        url = self.config.endpoint + API_PREFIX + path
        if query:
            url += "?" + urlencode(sorted((k, v) for k, v in query.items() if v is not None), doseq=True)
        return url

    def _authed(self, method, url, body):
        token = self.session.token(self.deadline)
        response = self.transport.round_trip(method, url, {"Authorization": "Bearer " + token}, body, self.deadline)
        if response.status != 401:
            return response
        self.session.reauthenticate(token, self.deadline)
        token = self.session.token(self.deadline)
        return self.transport.round_trip(method, url, {"Authorization": "Bearer " + token}, body, self.deadline)

    def _send(self, method, url, body, safe):
        return self.transport.with_retry(lambda: self._authed(method, url, body),
                                         retry_transient if safe else None, self.deadline)

    def get(self, path, query=None):
        response = self._send("GET", self.api_url(path, query), None, True)
        if not 200 <= response.status <= 299:
            raise api_error_from("GET", path, response.status, response.body, response.request_id,
                                 _location_host(response))
        return _decode_json(response.body, "GET %s" % path) if response.body else None

    def write(self, method, path, body=None):
        payload = json.dumps(body).encode("utf-8") if body is not None else None
        response = self._send(method, self.api_url(path), payload, False)
        result = classify_write(method, path, response.status, response.body, response.request_id)
        self.accepted_writes.append(result.summary())
        return result

    def query(self, text, variables=None):
        payload = json.dumps({"query": text, "variables": variables}).encode("utf-8")
        response = self._send("POST", self.config.endpoint + GRAPHQL_PATH, payload, True)
        if response.status != 200:
            raise api_error_from("POST", GRAPHQL_PATH, response.status, response.body, response.request_id)
        parsed = _decode_json(response.body, "graphql response")
        if not isinstance(parsed, dict):
            raise OmniDDIError("decode graphql response: expected a JSON object")
        errors = parsed.get("errors") or []
        if errors:
            items = [{"message": sanitize_text(item.get("message")), "path": item.get("path"),
                      "code": sanitize_text((item.get("extensions") or {}).get("code") or "")} for item in errors]
            raise GraphQLError(items, response.request_id)
        return parsed.get("data") or {}

    def paginate(self, text, field, variables=None, page_size=100, max_pages=100, sort_by=None,
                 sort_order="asc", name=None):
        base = dict(variables or {})
        pagination = dict(base.get("pagination") or {})
        collected = []
        for page in range(max_pages):
            page_vars = dict(base)
            page_vars["pagination"] = dict(pagination, limit=page_size, offset=page * page_size)
            if sort_by:
                page_vars["pagination"].update(sortBy=sort_by, sortOrder=sort_order or "asc")
            data = self.query(text, page_vars).get(field) or {}
            items = data.get("items") or []
            collected.extend(items)
            if not items or (not data.get("hasMore") and (data.get("total") or 0) <= len(collected)):
                return collected
        raise PageOverflowError("%s returned more than %d items (%d pages of %d); narrow the query" % (
            name or field, page_size * max_pages, max_pages, page_size))

    def health(self):
        url = self.api_url("/health/")
        response = self.transport.with_retry(
            lambda: self.transport.round_trip("GET", url, None, None, self.deadline), retry_transient, self.deadline)
        if response.status != 200:
            raise api_error_from("GET", "/health/", response.status, response.body, response.request_id)
        return _decode_json(response.body, "GET /health/")

    def agent_tasks(self, correlation_id="", task_ids=()):
        if not task_ids:
            variables = {"pagination": {"filters": [eq_filter("correlationId", correlation_id)]}}
            return self.paginate(TASKS_QUERY, "agent_tasks_pagninated", variables, page_size=200, max_pages=10,
                                 sort_by="id")
        tasks = []
        for task_id in task_ids:
            variables = {"pagination": {"limit": 10, "offset": 0, "filters": [eq_filter("id", task_id)]}}
            data = self.query(TASKS_QUERY, variables).get("agent_tasks_pagninated") or {}
            tasks.extend(item for item in data.get("items") or [] if item.get("id") == task_id)
        return tasks

    def await_tasks(self, correlation_id="", task_ids=()):
        """Waits until every agent task of a write finished; task ids are preferred over the correlation id."""
        label = task_label(correlation_id, task_ids)
        started = self.deadline.remaining()
        interval = TASK_POLL[0]
        last = "no tasks visible yet"
        while True:
            try:
                tasks = self.agent_tasks(correlation_id, task_ids)
            except GraphQLError as err:
                if not task_ids and "cannot be filtered" in str(err):
                    raise NoTasksError(correlation_id, reason="this OmniDDI version cannot look jobs up by correlation "
                                                              "id and the write returned no task ids")
                raise
            except OmniDDIError as err:
                if self.deadline.expired():
                    raise OperationTimeout(label, correlation_id=correlation_id, last_status=last, cause=str(err))
                raise OmniDDIError("poll %s: %s" % (label, err))
            failed = [task for task in tasks if task_status(task) in TASK_FAILED]
            if failed:
                raise TaskFailedError(failed[0].get("id"), correlation_id, sanitize_logs(failed[0].get("logs")))
            missing = sorted(set(task_ids) - {task.get("id") for task in tasks})
            if tasks and not missing and all(task_status(task) in TASK_DONE for task in tasks):
                return tasks
            if (not tasks or missing) and started - self.deadline.remaining() >= TASK_EMPTY_GRACE:
                raise NoTasksError(correlation_id, missing or task_ids)
            if tasks:
                last = ", ".join("task %s %s" % (task.get("id"), task.get("status")) for task in tasks)
            if not self.deadline.sleep(interval):
                raise OperationTimeout(label, correlation_id=correlation_id, last_status=last)
            interval = min(interval * 2, TASK_POLL[1])

    def await_write(self, result, tolerate_no_tasks=False):
        """Waits for the write's agent tasks; returns a warning when only the follow-up sync failed."""
        if result is None:
            return None
        if result.correlation_id or result.task_ids:
            try:
                self.await_tasks(result.correlation_id, result.task_ids)
            except NoTasksError:
                if not tolerate_no_tasks:
                    raise
        if result.sync_correlation_id:
            try:
                self.await_tasks(result.sync_correlation_id)
            except (OmniDDIError,) as err:
                if isinstance(err, OperationTimeout) and self.deadline.expired():
                    raise
                return str(SyncTaskError(err))
        return None

    def await_approval(self, request_id):
        interval = APPROVAL_POLL[0]
        while True:
            try:
                request = self.get("/requests/%s" % request_id) or {}
            except OmniDDIError as err:
                if self.deadline.expired():
                    raise OperationTimeout("approval request %s" % request_id, request_id=request_id)
                raise OmniDDIError("poll approval request %s: %s" % (request_id, err))
            status = str(request.get("status") or "").lower()
            if status == "applied":
                return request
            if status in ("rejected", "withdrawn"):
                raise ApprovalRejectedError(request_id, status)
            if not self.deadline.sleep(interval):
                raise OperationTimeout("approval request %s" % request_id, request_id=request_id)
            interval = min(interval * 2, APPROVAL_POLL[1])

    def find_pending_requests(self, action_type, match):
        variables = {"status": "PENDING", "pagination": {"filters": [eq_filter("actionType", action_type)]}}
        rows = self.paginate(REQUESTS_QUERY, "requestsPaginated", variables, page_size=100, max_pages=50,
                             sort_by="id")
        return [row for row in rows if match(_details(row))]

    def find_recently_applied(self, action_type, within, match):
        cutoff = datetime.now(timezone.utc) - within
        for page in range(5):
            variables = {"status": "APPLIED", "pagination": {
                "filters": [eq_filter("actionType", action_type)], "limit": 100, "offset": page * 100,
                "sortBy": "id", "sortOrder": "desc"}}
            data = self.query(REQUESTS_QUERY, variables).get("requestsPaginated") or {}
            items = data.get("items") or []
            for row in items:
                stamp = parse_time(row.get("appliedOn")) or parse_time(row.get("submittedOn"))
                if stamp is not None and stamp < cutoff:
                    return None
                if match(_details(row)):
                    return row
            if not items or not data.get("hasMore"):
                return None
        return None


RECENT_APPLIED_WINDOW = timedelta(days=7)


def _location_host(response):
    location = response.headers.get("Location") if response.headers is not None else None
    return urlparse(location).hostname if location else ""
