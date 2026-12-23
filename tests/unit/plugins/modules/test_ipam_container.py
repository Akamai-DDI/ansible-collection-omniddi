# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

from ansible_collections.akamai_ddi.omniddi.plugins.modules import ipam_container
from ansible_collections.akamai_ddi.omniddi.tests.unit.plugins.modules.ipam_fakes import Tree, node, tag_writes, writes

EMEA = node(10, "CONTAINER", 1, "10.20.0.0/16", "EMEA", owner="net")
V6 = node(20, "CONTAINER", 2, "2001:db8:100::/40", "v6-emea")


def created(tree):
    def answer(body):
        tree.add(node(11, "CONTAINER", body["parent_id"], body["cidr"], body["name"],
                      description=body.get("description"), owner=body.get("owner")))
        return {"id": 11, "type": "CONTAINER", "parent_id": body["parent_id"], "label": body["name"]}
    return answer


def test_creates_container_with_tags(run_module, fake_client):
    tree = Tree(fake_client)
    fake_client.on_write("POST", "/ipam/containers", created(tree), 201)
    args = {"parent_id": 1, "cidr": "10.30.0.0/16", "name": "APAC", "owner": "net", "tags": {"Environment": "prod"}}
    result = run_module(ipam_container, args, diff=True)
    assert result["changed"] is True
    assert result["id"] == 11
    assert writes(fake_client, "POST")[0][3] == {"parent_id": 1, "name": "APAC", "cidr": "10.30.0.0/16",
                                                 "owner": "net"}
    assert tag_writes(fake_client)[0][3] == {"object_type": "NETWORK_CONTAINER", "object_id": 11, "level": "SPACE",
                                             "definition_id": 7, "values": ["prod"]}
    assert result["container"]["tags"] == {"Environment": "prod"}
    assert result["diff"]["before"] == {}
    assert result["diff"]["after"]["cidr"] == "10.30.0.0/16"


def test_second_run_changes_nothing(run_module, fake_client):
    tree = Tree(fake_client, EMEA)
    tree.tags[("NETWORK_CONTAINER", 10)] = {"Environment": ["prod"]}
    args = {"parent_id": 1, "cidr": "10.20.0.0/16", "name": "EMEA", "owner": "net", "tags": {"Environment": "prod"}}
    result = run_module(ipam_container, args)
    assert result["changed"] is False
    assert writes(fake_client) == []


def test_updates_fields_sending_all_four(run_module, fake_client):
    Tree(fake_client, EMEA)
    fake_client.on_write("PUT", "/ipam/containers/10", {"id": 10})
    result = run_module(ipam_container, {"cidr": "10.20.0.0/16", "description": "Europe"}, diff=True)
    assert result["changed"] is True
    assert writes(fake_client, "PUT", "/ipam/containers/10")[0][3] == {
        "name": "EMEA", "description": "Europe", "vlan": "", "owner": "net"}
    assert result["diff"]["before"]["description"] is None


def test_check_mode_reports_create_without_writing(run_module, fake_client):
    Tree(fake_client)
    result = run_module(ipam_container, {"parent_id": 1, "cidr": "10.30.0.0/16", "name": "APAC",
                                         "tags": {"Environment": "prod"}}, check_mode=True, diff=True)
    assert result["changed"] is True
    assert result["container"]["tags"] == {"Environment": "prod"}
    assert writes(fake_client) == []


def test_check_mode_reports_update_without_writing(run_module, fake_client):
    Tree(fake_client, EMEA)
    result = run_module(ipam_container, {"id": 10, "owner": "other", "tags": {"Owner": "me"}}, check_mode=True,
                        diff=True)
    assert result["changed"] is True
    assert result["diff"]["after"]["owner"] == "other"
    assert result["diff"]["after"]["tags"] == {"Owner": "me"}
    assert writes(fake_client) == []


def test_ipv6_spelling_is_the_same_container(run_module, fake_client):
    Tree(fake_client, V6)
    result = run_module(ipam_container, {"cidr": "2001:DB8:0100:0::/40", "name": "v6-emea", "parent_id": 2})
    assert result["changed"] is False
    assert result["id"] == 20


def test_host_bits_are_refused(run_module, fake_client):
    Tree(fake_client)
    result = run_module(ipam_container, {"parent_id": 1, "cidr": "10.30.1.0/16", "name": "x"}, expect_fail=True)
    assert "host bits set" in result["msg"]
    assert writes(fake_client) == []


def test_refuses_parent_that_is_not_immediate(run_module, fake_client):
    Tree(fake_client, EMEA)
    result = run_module(ipam_container, {"parent_id": 1, "cidr": "10.20.8.0/21", "name": "x"}, expect_fail=True)
    assert "Set parent_id = 10" in result["msg"]
    assert writes(fake_client) == []


def test_ancestor_parent_matches_but_other_parent_fails(run_module, fake_client):
    Tree(fake_client, EMEA, node(12, "CONTAINER", 10, "10.20.8.0/21", "DE"))
    assert run_module(ipam_container, {"cidr": "10.20.8.0/21", "parent_id": 1})["changed"] is False
    result = run_module(ipam_container, {"cidr": "10.20.8.0/21", "parent_id": 2}, expect_fail=True)
    assert "parent_id cannot change" in result["msg"]


def test_purge_tags_false_keeps_other_tags(run_module, fake_client):
    tree = Tree(fake_client, EMEA)
    tree.tags[("NETWORK_CONTAINER", 10)] = {"Owner": ["ops"]}
    result = run_module(ipam_container, {"id": 10, "tags": {"Environment": "prod"}, "purge_tags": False})
    assert result["changed"] is True
    assert [call[3]["definition_id"] for call in tag_writes(fake_client)] == [7]
    assert result["container"]["tags"] == {"Environment": "prod", "Owner": "ops"}


def test_unset_tags_are_left_alone(run_module, fake_client):
    tree = Tree(fake_client, EMEA)
    tree.tags[("NETWORK_CONTAINER", 10)] = {"Owner": ["ops"]}
    assert run_module(ipam_container, {"id": 10})["changed"] is False
    assert writes(fake_client) == []


def test_deletes_and_is_idempotent(run_module, fake_client):
    tree = Tree(fake_client, EMEA)

    def delete(_body):
        tree.nodes.pop(10)
    fake_client.on_write("DELETE", "/ipam/containers/10", delete, 204)
    result = run_module(ipam_container, {"cidr": "10.20.0.0/16", "state": "absent"}, diff=True)
    assert result["changed"] is True
    assert result["diff"]["after"] == {}
    again = run_module(ipam_container, {"cidr": "10.20.0.0/16", "state": "absent"})
    assert again["changed"] is False
    assert len(writes(fake_client, "DELETE")) == 1


def test_delete_with_children_needs_reparent_or_force(run_module, fake_client):
    tree = Tree(fake_client, EMEA, node(30, "SUBNET", 10, "10.20.1.0/24"))
    result = run_module(ipam_container, {"id": 10, "state": "absent"}, expect_fail=True)
    assert "1 child network(s)" in result["msg"]

    def delete(_body):
        tree.nodes.pop(10)
    fake_client.on_write("DELETE", "/ipam/containers/10?reparent_children=true", delete, 204)
    assert run_module(ipam_container, {"id": 10, "state": "absent", "reparent_children": True})["changed"] is True


def test_force_skips_the_child_check(run_module, fake_client):
    tree = Tree(fake_client, EMEA, node(30, "SUBNET", 10, "10.20.1.0/24"))
    fake_client.on_write("DELETE", "/ipam/containers/10", lambda _body: tree.nodes.pop(10) and None, 204)
    assert run_module(ipam_container, {"id": 10, "state": "absent", "force": True})["changed"] is True


def test_check_mode_delete_writes_nothing(run_module, fake_client):
    Tree(fake_client, EMEA)
    assert run_module(ipam_container, {"id": 10, "state": "absent"}, check_mode=True)["changed"] is True
    assert writes(fake_client) == []


def test_unknown_tag_definition_fails_before_writing_tags(run_module, fake_client):
    Tree(fake_client, EMEA)
    result = run_module(ipam_container, {"id": 10, "tags": {"Nope": "x"}}, expect_fail=True)
    assert "tag definition(s) not found: Nope" in result["msg"]
    assert tag_writes(fake_client) == []
