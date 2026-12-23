# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import APIError
from ansible_collections.akamai_ddi.omniddi.plugins.modules import ipam_subnet
from ansible_collections.akamai_ddi.omniddi.tests.unit.plugins.modules.ipam_fakes import (
    Tree,
    node,
    tag_writes,
    warnings_seen,
    writes,
)

EMEA = node(10, "CONTAINER", 1, "10.20.0.0/16", "EMEA")
WEB = node(30, "SUBNET", 10, "10.20.1.0/24", "web", vlan="120", owner="net")
V6 = node(31, "SUBNET", 2, "2001:db8:100:1::/64", "v6-web")


def posted(tree, new_id=40):
    def answer(body):
        cidr = "%s/%s" % (body["network_addr"], body["prefix"])
        tree.add(node(new_id, "SUBNET", body.get("parent_id") or 10, cidr, body.get("name") or cidr,
                      vlan=body.get("vlan"), owner=body.get("owner")))
        return {"id": new_id, "type": "SUBNET", "parent_id": body.get("parent_id") or 10, "cidr": cidr}
    return answer


def test_creates_specific_subnet(run_module, fake_client):
    tree = Tree(fake_client, EMEA)
    fake_client.on_write("POST", "/ipam/subnets", posted(tree), 201)
    result = run_module(ipam_subnet, {"cidr": "10.20.2.0/24", "name": "db", "vlan_id": 7, "tags": {"Apps": "x"}})
    assert result["changed"] is True
    assert writes(fake_client, "POST")[0][3] == {"network_addr": "10.20.2.0", "prefix": 24, "protocol": "IPv4",
                                                 "name": "db", "vlan": "7"}
    assert result["subnet"]["cidr"] == "10.20.2.0/24"
    assert result["subnet"]["network_addr"] == "10.20.2.0"
    assert tag_writes(fake_client)[0][3]["object_type"] == "SUBNET"


def test_existing_subnet_is_unchanged(run_module, fake_client):
    Tree(fake_client, EMEA, WEB)
    result = run_module(ipam_subnet, {"cidr": "10.20.1.0/24", "name": "web", "vlan_id": 120, "parent_id": 1})
    assert result["changed"] is False
    assert writes(fake_client) == []


def test_ipv6_respelling_matches(run_module, fake_client):
    Tree(fake_client, V6)
    result = run_module(ipam_subnet, {"cidr": "2001:DB8:100:1:0::/64", "name": "v6-web"})
    assert result["changed"] is False
    assert result["id"] == 31


def test_updates_owner_and_clears_vlan(run_module, fake_client):
    Tree(fake_client, EMEA, WEB)
    fake_client.on_write("PUT", "/ipam/subnets/30", {"id": 30})
    result = run_module(ipam_subnet, {"id": 30, "owner": "ops", "vlan": ""}, diff=True)
    assert result["changed"] is True
    assert writes(fake_client, "PUT")[0][3] == {"description": "", "owner": "ops", "vlan": ""}


def test_check_mode_update_writes_nothing(run_module, fake_client):
    Tree(fake_client, EMEA, WEB)
    result = run_module(ipam_subnet, {"id": 30, "name": "web2"}, check_mode=True, diff=True)
    assert result["changed"] is True
    assert result["diff"]["after"]["name"] == "web2"
    assert writes(fake_client) == []


def test_allocates_next_free_block_once(run_module, fake_client):
    tree = Tree(fake_client, EMEA)
    fake_client.on_get("/ipam/next-free-subnet", {"container": {"id": 10, "cidr": "10.20.0.0/16"},
                                                  "cidr": "10.20.0.0/26"})
    fake_client.on_write("POST", "/ipam/subnets", posted(tree), 201)
    args = {"parent_id": 10, "prefix_length": 26, "name": "app-3", "exclude": ["10.20.4.0/24"]}
    first = run_module(ipam_subnet, args)
    assert first["changed"] is True
    assert first["subnet"]["cidr"] == "10.20.0.0/26"
    assert fake_client.calls[[c[0] for c in fake_client.calls].index("get")][2] == {
        "container_id": 10, "prefix_length": 26, "exclude": ["10.20.4.0/24"]}
    second = run_module(ipam_subnet, args)
    assert second["changed"] is False
    assert second["id"] == first["id"]
    assert len(writes(fake_client, "POST", "/ipam/subnets")) == 1


def test_allocation_retries_when_block_was_taken(run_module, fake_client):
    tree = Tree(fake_client, EMEA)
    blocks = iter(["10.20.0.0/26", "10.20.0.64/26"])
    fake_client.on_get("/ipam/next-free-subnet", lambda _q: {"cidr": next(blocks)})

    def post(body):
        if body["network_addr"] == "10.20.0.0":
            raise APIError(400, "POST", "/ipam/subnets", "overlaps", structured=True)
        return posted(tree)(body)
    fake_client.on_write("POST", "/ipam/subnets", post, 201)
    result = run_module(ipam_subnet, {"parent_id": 10, "prefix_length": 26, "name": "app-4"})
    assert result["subnet"]["cidr"] == "10.20.0.64/26"
    assert len(writes(fake_client, "POST")) == 2


def test_check_mode_allocation_reports_free_block(run_module, fake_client):
    Tree(fake_client, EMEA)
    fake_client.on_get("/ipam/next-free-subnet", {"cidr": "10.20.0.0/26"})
    result = run_module(ipam_subnet, {"parent_id": 10, "prefix_length": 26, "name": "app-5"}, check_mode=True)
    assert result["changed"] is True
    assert result["subnet"]["cidr"] == "10.20.0.0/26"
    assert writes(fake_client) == []


def test_no_free_block_fails(run_module, fake_client):
    Tree(fake_client, EMEA)
    fake_client.on_get("/ipam/next-free-subnet", APIError(409, "GET", "/ipam/next-free-subnet", "full",
                                                          "NO_FREE_SUBNET", structured=True))
    result = run_module(ipam_subnet, {"parent_id": 10, "prefix_length": 26, "name": "app-6"}, expect_fail=True)
    assert "No free /26 block in container 10" in result["msg"]


def test_allocation_needs_name(run_module, fake_client):
    Tree(fake_client, EMEA)
    result = run_module(ipam_subnet, {"parent_id": 10, "prefix_length": 26}, expect_fail=True)
    assert "missing: name" in result["msg"]


def test_prefix_mismatch_on_existing_fails(run_module, fake_client):
    Tree(fake_client, EMEA, WEB)
    result = run_module(ipam_subnet, {"parent_id": 10, "prefix_length": 26, "name": "web"}, expect_fail=True)
    assert "is a /24, not a /26" in result["msg"]


def test_delete_refuses_dhcp_subnet_without_force(run_module, fake_client):
    tree = Tree(fake_client, EMEA, WEB)
    tree.dhcp[30] = {}
    result = run_module(ipam_subnet, {"cidr": "10.20.1.0/24", "state": "absent"}, expect_fail=True)
    assert "still has DHCP service configured" in result["msg"]

    def delete(_body):
        tree.nodes.pop(30)
    fake_client.on_write("DELETE", "/ipam/subnets/30", delete)
    assert run_module(ipam_subnet, {"cidr": "10.20.1.0/24", "state": "absent", "force": True})["changed"] is True
    assert run_module(ipam_subnet, {"cidr": "10.20.1.0/24", "state": "absent"})["changed"] is False


def test_check_mode_delete_writes_nothing(run_module, fake_client):
    Tree(fake_client, EMEA, WEB)
    assert run_module(ipam_subnet, {"id": 30, "state": "absent"}, check_mode=True)["changed"] is True
    assert writes(fake_client) == []


def test_ambiguous_create_adopts_the_subnet(run_module, fake_client):
    tree = Tree(fake_client, EMEA)

    def post(body):
        posted(tree)(body)
        raise APIError(502, "POST", "/ipam/subnets", "bad gateway")
    fake_client.on_write("POST", "/ipam/subnets", post)
    result = run_module(ipam_subnet, {"cidr": "10.20.9.0/24", "parent_id": 10})
    assert result["id"] == 40
    assert any("Adopted" in warning for warning in warnings_seen())


def test_delete_by_name_needs_no_prefix_length(run_module, fake_client):
    Tree(fake_client, EMEA, WEB)
    assert run_module(ipam_subnet, {"name": "web", "parent_id": 10, "state": "absent"}, check_mode=True)["changed"] is True
    assert writes(fake_client) == []
