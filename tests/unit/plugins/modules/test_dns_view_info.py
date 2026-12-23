# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

from ansible_collections.akamai_ddi.omniddi.plugins.modules import dns_view_info

VIEWS = {"viewsPaginated": {"items": [
    {"id": 3, "name": "external", "description": "", "serverGroupIds": [2, 1], "aclDetails": {"id": 9},
     "forwarders": [{"ip": "192.0.2.1", "port": 53}], "tags": {"Environment": "prod"}},
    {"id": 1, "name": "internal", "description": "Corp", "serverGroupIds": None, "aclDetails": None,
     "forwarders": None, "tags": None},
], "total": 2, "hasMore": False}}


def test_lists_views_sorted_by_id(run_module, fake_client):
    fake_client.on_query("Views", VIEWS)
    result = run_module(dns_view_info, {})
    assert result["changed"] is False
    assert [view["id"] for view in result["views"]] == [1, 3]
    external = result["views"][1]
    assert external["description"] is None
    assert external["server_group_ids"] == [1, 2]
    assert external["view_acl_id"] == 9
    assert external["tags"] == {"Environment": "prod"}


def test_name_and_tag_filters_are_sent(run_module, fake_client):
    fake_client.on_query("Views", VIEWS)
    result = run_module(dns_view_info, {"name": "external", "tags": {"Environment": "prod"}})
    assert [view["name"] for view in result["views"]] == ["external"]
    assert fake_client.calls[0][2]["pagination"]["filters"] == [
        {"field": "tag.Environment", "operator": "EQ", "value": "prod"},
        {"field": "name", "operator": "EQ", "value": "external", "caseInsensitive": False},
    ]


def test_by_id_returns_empty_list_when_missing(run_module, fake_client):
    fake_client.on_query("ViewByID", {"viewById": None})
    assert run_module(dns_view_info, {"id": 99})["views"] == []
