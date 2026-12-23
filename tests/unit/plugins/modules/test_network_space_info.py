# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

from ansible_collections.akamai_ddi.omniddi.plugins.modules import network_space_info

SPACES = {"networkSpacesPaginated": {"items": [
    {"id": 2, "name": "Lab", "description": None, "isDefault": False, "state": "ACTIVE", "available": True,
     "serverCount": 1},
    {"id": 1, "name": "Default", "description": "", "isDefault": True, "state": "ACTIVE", "available": True,
     "serverCount": 3},
], "total": 2, "hasMore": False}}


def test_lists_spaces_sorted_by_id(run_module, fake_client):
    fake_client.on_query("NetworkSpaces", SPACES)
    result = run_module(network_space_info, {})
    assert result["changed"] is False
    assert [space["id"] for space in result["network_spaces"]] == [1, 2]
    assert result["network_spaces"][0]["is_default"] is True


def test_filters_by_exact_name(run_module, fake_client):
    fake_client.on_query("NetworkSpaces", SPACES)
    result = run_module(network_space_info, {"name": "Lab"})
    assert [space["name"] for space in result["network_spaces"]] == ["Lab"]
    sent = fake_client.calls[0][2]["pagination"]["filters"]
    assert sent == [{"field": "name", "operator": "EQ", "value": "Lab"}]


def test_by_id_returns_empty_list_when_missing(run_module, fake_client):
    fake_client.on_query("NetworkSpaceByID", {"networkSpaceById": None})
    result = run_module(network_space_info, {"id": 99})
    assert result["network_spaces"] == []
