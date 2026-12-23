# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

from ansible_collections.akamai_ddi.omniddi.plugins.modules import audit_log_info
from ansible_collections.akamai_ddi.omniddi.tests.unit.plugins.modules.ipam_fakes import warnings_seen


def page(items, has_more=False, total=None):
    return {"auditLogsPaginated": {"items": items, "total": len(items) if total is None else total,
                                   "hasMore": has_more}}


def entry(entry_id, username="automation@example.test", action="create_zone"):
    return {"id": entry_id, "action": action, "userId": 3, "username": username, "timestamp": "2026-12-07T10:00:00",
            "success": True, "resourceId": "9", "resourceType": "zone", "resourceName": "example.test",
            "eventType": "Created", "description": "Created zone"}


def test_returns_entries_newest_first_with_server_filters(run_module, fake_client):
    fake_client.on_query("AuditLogs", page([entry(2), entry(1)]))
    result = run_module(audit_log_info, {"actions": ["create_zone"], "days": 2, "success": True})
    assert [item["id"] for item in result["entries"]] == [2, 1]
    assert result["entries"][0]["resource_name"] == "example.test"
    variables = fake_client.calls[0][2]
    assert variables["action"] == ["create_zone"] and variables["days"] == 2 and variables["success"] is True
    assert variables["pagination"]["sortOrder"] == "desc"


def test_filters_actor_without_case_and_applies_limit(run_module, fake_client):
    fake_client.on_query("AuditLogs", page([entry(3, "Other"), entry(2, "AUTOMATION@example.test"), entry(1)]))
    result = run_module(audit_log_info, {"actor": "automation@example.test", "limit": 1})
    assert [item["id"] for item in result["entries"]] == [2]


def test_rejects_non_positive_limit(run_module):
    result = run_module(audit_log_info, {"limit": 0}, expect_fail=True)
    assert "positive" in result["msg"]


def test_warns_when_the_page_cap_stops_reading(run_module, fake_client, monkeypatch):
    monkeypatch.setattr(audit_log_info, "MAX_PAGES", 2)
    fake_client.on_query("AuditLogs", page([entry(1, "Other")], has_more=True, total=500))
    result = run_module(audit_log_info, {"actor": "automation@example.test"})
    assert result["entries"] == []
    assert any("Stopped after reading 200" in warning for warning in warnings_seen())
