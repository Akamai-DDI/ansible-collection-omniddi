# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

from ansible_collections.akamai_ddi.omniddi.plugins.modules import ipam_container_info
from ansible_collections.akamai_ddi.omniddi.tests.unit.plugins.modules.ipam_fakes import Tree, node

NODES = (node(10, "CONTAINER", 1, "10.0.0.0/8", "core", tags={"Environment": "prod"}),
         node(11, "CONTAINER", 10, "10.20.0.0/16", "edge", tags={"Environment": "dev"}),
         node(12, "SUBNET", 11, "10.20.1.0/24", "web"))


def test_lists_containers_filtered_by_tag(run_module, fake_client):
    Tree(fake_client, *NODES)
    result = run_module(ipam_container_info, {"tags": {"Environment": "dev"}})
    assert result["changed"] is False
    assert [item["id"] for item in result["containers"]] == [11]
    assert result["containers"][0]["tags"] == {"Environment": "dev"}


def test_by_cidr_keeps_user_spelling(run_module, fake_client):
    Tree(fake_client, *NODES)
    result = run_module(ipam_container_info, {"cidr": "10.20.0.0/16 "})
    assert result["containers"][0]["cidr"] == "10.20.0.0/16"
    assert result["containers"][0]["name"] == "edge"


def test_missing_is_an_empty_list(run_module, fake_client):
    Tree(fake_client, *NODES)
    assert run_module(ipam_container_info, {"cidr": "10.99.0.0/16"})["containers"] == []
