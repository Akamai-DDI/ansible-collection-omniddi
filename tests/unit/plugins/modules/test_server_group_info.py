# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

from ansible_collections.akamai_ddi.omniddi.plugins.modules import server_group_info

GROUPS = {"serverGroupsPaginated": {"items": [
    {"id": 6, "name": "edge", "description": None, "type": "dns", "dnsVendorId": 1, "dhcpVendorId": None,
     "protocol": "IPv4", "protocolId": "x"},
    {"id": 5, "name": "edge", "description": "", "type": "dhcp", "dnsVendorId": None, "dhcpVendorId": 2,
     "protocol": "Both", "protocolId": 3},
], "total": 2, "hasMore": False}}


def by_id(variables):
    group = next(item for item in GROUPS["serverGroupsPaginated"]["items"] if item["id"] == variables["id"])
    return {"serverGroupById": dict(group, serversList=[{"id": 9, "sg_role": "SECONDARY"},
                                                        {"id": 4, "sg_role": "PRIMARY"}])}


def test_lists_groups_sorted(run_module, fake_client):
    fake_client.on_query("ServerGroups", GROUPS)
    result = run_module(server_group_info, {"type": "dhcp"})
    assert fake_client.calls[0][2] == {"pagination": {}, "type": "dhcp"}
    assert [group["id"] for group in result["server_groups"]] == [5]
    assert result["server_groups"][0]["scope_id"] == "3"
    assert "servers" not in result["server_groups"][0]


def test_by_name_adds_servers_and_tags(run_module, fake_client):
    fake_client.on_query("ServerGroups", GROUPS)
    fake_client.on_query("ServerGroupByID", by_id)
    fake_client.on_query("TagValues", lambda v: {"tagValues": [
        {"definitionId": 7, "level": "SPACE", "name": "Environment", "multiValue": False, "values": ["prod"],
         "origin": "OWN" if v["objectType"] == "DHCP_SERVER_GROUP" else "INHERITED"}]})
    result = run_module(server_group_info, {"name": "edge"})
    groups = result["server_groups"]
    assert [group["id"] for group in groups] == [5, 6]
    assert groups[0]["servers"] == [{"server_id": 4, "role": "primary"}, {"server_id": 9, "role": "secondary"}]
    assert groups[0]["tags"] == {"Environment": "prod"}
    assert groups[1]["tags"] == {}
    assert groups[1]["scope_id"] is None


def test_by_id_missing_is_empty(run_module, fake_client):
    fake_client.on_query("ServerGroupByID", {"serverGroupById": None})
    assert run_module(server_group_info, {"id": 99})["server_groups"] == []
