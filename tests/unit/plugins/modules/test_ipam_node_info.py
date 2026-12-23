# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

from ansible_collections.akamai_ddi.omniddi.plugins.modules import ipam_node_info
from ansible_collections.akamai_ddi.omniddi.tests.unit.plugins.modules.ipam_fakes import Tree, node


def test_finds_family_by_protocol(run_module, fake_client):
    Tree(fake_client)
    result = run_module(ipam_node_info, {"protocol": "IPv6"})
    assert result["found"] is True
    assert result["node"]["id"] == 2
    assert result["node"]["type"] == "FAMILY"


def test_finds_by_cidr_and_type(run_module, fake_client):
    Tree(fake_client, node(10, "CONTAINER", 1, "10.0.0.0/8"), node(12, "SUBNET", 10, "10.20.1.0/24"))
    assert run_module(ipam_node_info, {"cidr": "10.0.0.0/8"})["node"]["id"] == 10
    assert run_module(ipam_node_info, {"cidr": "10.20.1.0/24", "type": "SUBNET"})["node"]["id"] == 12
    missing = run_module(ipam_node_info, {"cidr": "10.0.0.0/8", "type": "SUBNET"})
    assert missing["found"] is False
    assert missing["node"] == {}


def test_by_id_with_wrong_type_fails(run_module, fake_client):
    Tree(fake_client, node(12, "SUBNET", 1, "10.20.1.0/24"))
    result = run_module(ipam_node_info, {"id": 12, "type": "CONTAINER"}, expect_fail=True)
    assert "is a SUBNET, not a CONTAINER" in result["msg"]


def test_protocol_with_other_type_fails(run_module, fake_client):
    Tree(fake_client)
    result = run_module(ipam_node_info, {"protocol": "IPv4", "type": "SUBNET"}, expect_fail=True)
    assert "type must be FAMILY" in result["msg"]
