# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

import json

import pytest

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils import client as client_mod
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.client import Client, classify_write
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import (
    APIError,
    ApprovalRejectedError,
    ApprovalRequiredError,
    ApprovalUntrackedError,
    GraphQLError,
    MissingTaskHandleError,
    OmniDDIError,
    NoTasksError,
    PageOverflowError,
    TaskFailedError,
    is_duplicate,
    is_not_found,
)
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.transport import Config, Deadline
from ansible_collections.akamai_ddi.omniddi.tests.unit.plugins.module_utils.fakes import ENDPOINT, ScriptedTransport, response


def raw(body):
    return json.dumps(body).encode()


class FixedSession:
    network_space_id = 1

    def token(self, deadline=None):
        return "token"

    def reauthenticate(self, rejected, deadline=None):
        return None


def make_client(seconds=60):
    cfg = Config(endpoint=ENDPOINT, username="automation@example.test", password="test-only", session_cache=False)
    transport = ScriptedTransport(cfg)
    return Client(cfg, transport=transport, session=FixedSession(), deadline=Deadline(seconds)), transport


@pytest.mark.parametrize("body, request_id", [
    ({"request_id": 41}, 41),
    ({"requests": [{"id": 88}]}, 88),
    ({"detail": "View creation request submitted for approval (request ID: 123)"}, 123),
    ({"detail": "Subnet creation request submitted (Request Id: 9)"}, 9),
])
def test_202_with_request_id_requires_approval(body, request_id):
    with pytest.raises(ApprovalRequiredError) as caught:
        classify_write("POST", "/zones/", 202, raw(body), "rid")
    assert caught.value.request_id == request_id


def test_202_with_approval_wording_but_no_id_is_untracked():
    with pytest.raises(ApprovalUntrackedError):
        classify_write("POST", "/zones/", 202, raw({"detail": "submitted for approval. Track it on Requests."}), "")


def test_202_with_correlation_id_is_async_success_even_with_approval_words():
    result = classify_write("POST", "/zones/", 202, raw({"correlation_id": "c1", "detail": "approval"}), "")
    assert result.correlation_id == "c1"


def test_sync_write_exposes_ids_and_requires_correlation_when_asked():
    result = classify_write("POST", "/zones/", 201, raw({"zone_id": 9, "id": 0}), "")
    assert result.int_field("id", "zone_id") == 9
    with pytest.raises(MissingTaskHandleError):
        result.require_correlation_id()


def test_error_status_becomes_api_error_with_validation_details():
    with pytest.raises(APIError) as caught:
        classify_write("POST", "/records/", 422,
                       raw({"detail": [{"loc": ["body", "name"], "msg": "Field required"}]}), "rid")
    assert "body.name: Field required" in str(caught.value)
    assert is_duplicate(caught.value) is False


def test_not_found_rules():
    found = APIError(404, "GET", "/zones/1", "Zone not found", structured=True)
    unknown_route = APIError(404, "GET", "/zones/1", "Not Found", structured=False)
    put = APIError(404, "PUT", "/zones/1", "Zone not found", structured=True)
    assert is_not_found(found) and not is_not_found(unknown_route) and not is_not_found(put)


def test_duplicate_detection():
    assert is_duplicate(APIError(409, "POST", "/zones/"))
    assert is_duplicate(APIError(400, "POST", "/zones/", "Zone already exists"))


def test_graphql_errors_raise_with_codes():
    client, transport = make_client()
    transport.add("POST", "/graphql", response(200, {"data": None, "errors": [
        {"message": "Permission denied: read_servers", "extensions": {"code": "FORBIDDEN"}}]}))
    with pytest.raises(GraphQLError) as caught:
        client.query("query X { x }")
    assert caught.value.has_code("FORBIDDEN")


def test_paginate_collects_pages_and_refuses_overflow():
    client, transport = make_client()
    transport.add("POST", "/graphql",
                  response(200, {"data": {"things": {"items": [{"id": 1}], "total": 2, "hasMore": True}}}),
                  response(200, {"data": {"things": {"items": [{"id": 2}], "total": 2, "hasMore": False}}}))
    assert client.paginate("query T { t }", "things", page_size=1) == [{"id": 1}, {"id": 2}]
    offsets = [request["body"]["variables"]["pagination"]["offset"] for request in transport.requests]
    assert offsets == [0, 1]
    client, transport = make_client()
    transport.add("POST", "/graphql",
                  response(200, {"data": {"things": {"items": [{"id": 1}], "total": 9, "hasMore": True}}}))
    with pytest.raises(PageOverflowError):
        client.paginate("query T { t }", "things", page_size=1, max_pages=2)


def tasks_page(*tasks):
    return response(200, {"data": {"agent_tasks_pagninated": {"items": list(tasks), "total": len(tasks),
                                                              "hasMore": False}}})


def test_await_tasks_by_correlation_succeeds_when_all_tasks_complete(monkeypatch):
    monkeypatch.setattr(Deadline, "sleep", lambda self, seconds: True)
    client, transport = make_client()
    transport.add("POST", "/graphql", tasks_page({"id": 1, "status": "Queued"}),
                  tasks_page({"id": 1, "status": "Completed"}))
    assert client.await_tasks("c1")[0]["status"] == "Completed"
    sent = transport.requests[0]["body"]["variables"]["pagination"]["filters"]
    assert sent == [{"field": "correlationId", "operator": "EQ", "value": "c1"}]


def test_await_tasks_fails_fast_on_incomplete_task(monkeypatch):
    monkeypatch.setattr(Deadline, "sleep", lambda self, seconds: True)
    client, transport = make_client()
    transport.add("POST", "/graphql", tasks_page({"id": 4, "status": "Incomplete", "logs": "named failed"},
                                                 {"id": 5, "status": "Queued"}))
    with pytest.raises(TaskFailedError, match="named failed"):
        client.await_tasks("c1")


def test_await_tasks_gives_up_when_no_tasks_appear(monkeypatch):
    monkeypatch.setattr(client_mod, "TASK_EMPTY_GRACE", 0)
    monkeypatch.setattr(Deadline, "sleep", lambda self, seconds: True)
    client, transport = make_client()
    transport.add("POST", "/graphql", tasks_page())
    with pytest.raises(NoTasksError):
        client.await_tasks("c1")


@pytest.mark.parametrize("done", ["Completed", "Succeeded", "Applied"])
def test_await_write_confirms_by_task_ids_with_old_and_new_status_names(monkeypatch, done):
    monkeypatch.setattr(Deadline, "sleep", lambda self, seconds: True)
    client, transport = make_client()
    transport.add("POST", "/graphql", tasks_page({"id": 16, "status": "Running"}), tasks_page({"id": 16, "status": done}))
    result = classify_write("POST", "/zones/", 202, raw({"zone_id": 9, "correlation_id": "c1", "task_ids": [16]}), "")
    assert client.await_write(result) is None
    sent = [request["body"]["variables"]["pagination"]["filters"] for request in transport.requests]
    assert sent == [[{"field": "id", "operator": "EQ", "value": 16}]] * 2


def test_await_tasks_ignores_rows_for_other_ids_and_waits_for_every_task(monkeypatch):
    monkeypatch.setattr(Deadline, "sleep", lambda self, seconds: True)
    client, transport = make_client()
    transport.add("POST", "/graphql", tasks_page({"id": 1, "status": "Succeeded"}, {"id": 99, "status": "Failed"}),
                  tasks_page(), tasks_page({"id": 1, "status": "Succeeded"}), tasks_page({"id": 2, "status": "Succeeded"}))
    assert [task["id"] for task in client.await_tasks("c1", [1, 2])] == [1, 2]


@pytest.mark.parametrize("status", ["Failed", "Incomplete", "expired"])
def test_await_tasks_fails_on_failed_status_names(monkeypatch, status):
    monkeypatch.setattr(Deadline, "sleep", lambda self, seconds: True)
    client, transport = make_client()
    transport.add("POST", "/graphql", tasks_page({"id": 16, "status": status, "logs": "zone reload failed"}))
    with pytest.raises(TaskFailedError, match="zone reload failed"):
        client.await_tasks("c1", [16])


def test_one_missing_task_id_stops_after_the_grace_period(monkeypatch):
    monkeypatch.setattr(client_mod, "TASK_EMPTY_GRACE", 0)
    monkeypatch.setattr(Deadline, "sleep", lambda self, seconds: True)
    client, transport = make_client()
    transport.add("POST", "/graphql", tasks_page({"id": 1, "status": "Succeeded"}), tasks_page())
    with pytest.raises(NoTasksError, match="agent task\\(s\\) 2 not found"):
        client.await_tasks("c1", [1, 2])


def test_refused_correlation_filter_without_task_ids_is_treated_as_no_tasks(monkeypatch):
    monkeypatch.setattr(Deadline, "sleep", lambda self, seconds: True)
    client, transport = make_client()
    refusal = response(200, {"data": None, "errors": [{"message": "Jobs cannot be filtered by correlationId.",
                                                       "extensions": {"code": "BAD_USER_INPUT"}}]})
    transport.add("POST", "/graphql", refusal, refusal)
    result = classify_write("DELETE", "/zones/9", 202, raw({"correlation_id": "c1"}), "")
    assert client.await_write(result, tolerate_no_tasks=True) is None
    with pytest.raises(NoTasksError, match="cannot look jobs up by correlation id"):
        client.await_write(result)


def test_accepted_writes_are_recorded_without_bodies_and_approvals_are_not():
    client, transport = make_client()
    transport.add("POST", "/api/v1/zones/", response(202, {"zone_id": 9, "correlation_id": "c1", "task_ids": [16]}),
                  response(202, {"detail": "Approval required", "request_id": 7}))
    client.write("POST", "/zones/", {"name": "lab.example.test"})
    with pytest.raises(ApprovalRequiredError):
        client.write("POST", "/zones/", {"name": "lab.example.test"})
    assert client.accepted_writes == [{"method": "POST", "path": "/zones/", "status": 202, "ids": {"zone_id": 9},
                                       "correlation_id": "c1", "task_ids": [16]}]


def test_sync_task_failure_is_only_a_warning(monkeypatch):
    monkeypatch.setattr(Deadline, "sleep", lambda self, seconds: True)
    client, transport = make_client()
    transport.add("POST", "/graphql", tasks_page({"id": 1, "status": "Completed"}),
                  tasks_page({"id": 2, "status": "Incomplete"}))
    result = classify_write("POST", "/zones/", 202, raw({"correlation_id": "c1", "sync_correlation_id": "c2"}), "")
    warning = client.await_write(result)
    assert "follow-up sync did not finish" in warning


def test_await_approval_until_applied_and_rejection(monkeypatch):
    monkeypatch.setattr(Deadline, "sleep", lambda self, seconds: True)
    client, transport = make_client()
    transport.add("GET", "/api/v1/requests/5", response(200, {"status": "pending"}),
                  response(200, {"status": "APPROVED"}), response(200, {"status": "applied"}))
    assert client.await_approval(5)["status"] == "applied"
    client, transport = make_client()
    transport.add("GET", "/api/v1/requests/6", response(200, {"status": "rejected"}))
    with pytest.raises(ApprovalRejectedError):
        client.await_approval(6)


def test_find_pending_requests_matches_details():
    client, transport = make_client()
    transport.add("POST", "/graphql", response(200, {"data": {"requestsPaginated": {"items": [
        {"id": 3, "detailsJson": {"zone_id": 1}}, {"id": 4, "detailsJson": json.dumps({"zone_id": 2})}],
        "total": 2, "hasMore": False}}}))
    found = client.find_pending_requests("update_zone", lambda details: details.get("zone_id") == 2)
    assert [row["id"] for row in found] == [4]
    variables = transport.requests[0]["body"]["variables"]
    assert variables["status"] == "PENDING"
    assert variables["pagination"]["filters"][0]["value"] == "update_zone"


@pytest.mark.parametrize("method, path, body", [
    ("GET", "/api/v1/zones/1", b"<html>Sign in to the proxy</html>"),
    ("POST", "/graphql", b"<html>Sign in to the proxy</html>"),
    ("POST", "/graphql", b"[1, 2]"),
])
def test_non_json_bodies_become_omniddi_errors(method, path, body):
    client, transport = make_client()
    transport.add(method, path, response(200, body))
    with pytest.raises(OmniDDIError, match="decode"):
        if method == "GET":
            client.get("/zones/1")
        else:
            client.query("query X { x }")
