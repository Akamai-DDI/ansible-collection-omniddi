# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

from ansible_collections.akamai_ddi.omniddi.plugins.modules import ipam_subnet_info
from ansible_collections.akamai_ddi.omniddi.tests.unit.plugins.modules.ipam_fakes import Tree, node


def test_sends_field_and_tag_filters_to_omniddi(run_module, fake_client):
    Tree(fake_client, node(12, "SUBNET", 1, "10.20.1.0/24", "web"))
    args = {"scope_node_id": 1, "search": "web", "tags": {"Owner": "ops", "Environment": "prod"},
            "filters": [{"field": "name", "operator": "STARTS_WITH", "value": "we"}]}
    result = run_module(ipam_subnet_info, args)
    variables = fake_client.calls[0][2]
    assert variables["scope"] == {"scopeNodeId": 1, "includeDescendants": True}
    assert variables["pagination"] == {"search": "web", "filters": [
        {"field": "name", "operator": "STARTS_WITH", "value": "we"},
        {"field": "tag.Environment", "operator": "EQ", "value": "prod"},
        {"field": "tag.Owner", "operator": "EQ", "value": "ops"}]}
    assert result["subnets"][0]["cidr"] == "10.20.1.0/24"


def test_by_ipv6_cidr(run_module, fake_client):
    Tree(fake_client, node(13, "SUBNET", 2, "2001:db8:1::/64", "v6"))
    result = run_module(ipam_subnet_info, {"cidr": "2001:DB8:1:0::/64"})
    assert [item["id"] for item in result["subnets"]] == [13]


def test_by_id(run_module, fake_client):
    Tree(fake_client, node(13, "SUBNET", 2, "2001:db8:1::/64", "v6"))
    assert run_module(ipam_subnet_info, {"id": 13})["subnets"][0]["name"] == "v6"
