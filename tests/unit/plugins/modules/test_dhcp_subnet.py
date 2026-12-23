# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

import copy
import json

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import ApprovalRequiredError
from ansible_collections.akamai_ddi.omniddi.plugins.modules import dhcp_subnet
from ansible_collections.akamai_ddi.omniddi.tests.unit.plugins.modules.ipam_fakes import Tree, node, writes

WEB = node(30, "SUBNET", 1, "10.20.1.0/24", "web")
SERVED = {"id": 30, "networkAddr": "10.20.1.0", "prefix": 24, "isDhcp6": False, "serverGroupId": 5,
          "config": {"lease_time": 8, "lease_time_unit": "hrs", "enable_dhcp_service": True,
                     "ddns_config": {"ddns_ns_server": "10.0.0.2", "secure_updates": True, "tsig_key_id": 3}},
          "pools": json.dumps([{"pool": "10.20.1.100-10.20.1.199", "name": "", "client_class_id": None,
                                "option_data": []}]),
          "optionData": [{"code": 3, "data": "10.20.1.1", "name": "routers", "space": "dhcp4", "csv_format": True},
                         {"code": 6, "data": "10.0.0.53, 10.0.1.53", "name": "domain-name-servers"}],
          "subnet": "10.20.1.0/24", "vlans": [], "clientClasses": [{"id": 4}], "viewId": None, "keaSubnetId": 30,
          "sharedNetworkId": None, "createdOn": "2026-01-01", "updatedOn": "2026-01-01"}
PRESENT = {"cidr": "10.20.1.0/24", "server_group_id": 5,
           "pools": [{"pool": "10.20.1.100 - 10.20.1.199"}],
           "option_data": [{"code": 3, "data": "10.20.1.1", "space": "dhcp4"},
                           {"code": 6, "data": "10.0.0.53, 10.0.1.53"}],
           "lease_time": 8, "lease_time_unit": "hrs", "client_class_ids": [4],
           "ddns_config": {"tsig_key_id": 3}}


def tree_with(fake_client, dto=None):
    tree = Tree(fake_client, WEB)
    if dto is not None:
        tree.dhcp[30] = copy.deepcopy(dto)
    fake_client.on_query("DhcpSubnetById", lambda v: {"subnetById": copy.deepcopy(tree.dhcp.get(v["id"]))})
    return tree


def promote_answer(tree):
    def answer(body):
        tree.dhcp[30] = dict(copy.deepcopy(SERVED), serverGroupId=body["server_group_id"], config={}, pools=[],
                             optionData=[], clientClasses=[])
        return {"id": 30, "subnet_id": 30, "correlation_id": "c-promote"}
    return answer


def test_promotes_then_writes_settings(run_module, fake_client):
    tree = tree_with(fake_client)
    fake_client.on_write("PUT", "/ipam/subnets/30", promote_answer(tree))
    fake_client.on_write("PUT", "/dhcp/subnets/30", lambda body: tree.dhcp[30].update(
        pools=body["pools"], optionData=body["option_data"]) or {"correlation_id": "c-settings"})
    result = run_module(dhcp_subnet, {"cidr": "10.20.1.0/24", "server_group_id": 5,
                                      "pools": [{"pool": " 10.20.1.100-10.20.1.199 "}],
                                      "option_data": [{"code": 3, "data": "10.20.1.1"}]})
    assert result["changed"] is True
    assert writes(fake_client)[0][3] == {"server_group_id": 5}
    assert writes(fake_client)[1][3] == {"pools": [{"pool": "10.20.1.100-10.20.1.199"}],
                                         "option_data": [{"code": 3, "data": "10.20.1.1"}]}
    assert [call[1] for call in fake_client.calls if call[0] == "await_write"] == ["c-promote", "c-settings"]
    assert result["dhcp_subnet"]["server_group_id"] == 5


def test_second_run_is_a_no_op(run_module, fake_client):
    tree_with(fake_client, SERVED)
    result = run_module(dhcp_subnet, PRESENT)
    assert result["changed"] is False
    assert writes(fake_client) == []


def test_option_order_matters_and_only_changes_are_sent(run_module, fake_client):
    tree_with(fake_client, SERVED)
    fake_client.on_write("PUT", "/dhcp/subnets/30", {"correlation_id": "c"})
    reordered = dict(PRESENT, option_data=list(reversed(PRESENT["option_data"])), enable_ddns=True)
    result = run_module(dhcp_subnet, reordered, diff=True)
    assert result["changed"] is True
    assert sorted(writes(fake_client)[0][3]) == ["enable_ddns", "option_data"]
    assert result["diff"]["before"]["option_data"][0]["code"] == 3


def test_descriptor_mismatch_is_a_change(run_module, fake_client):
    tree_with(fake_client, SERVED)
    fake_client.on_write("PUT", "/dhcp/subnets/30", {})
    changed = dict(PRESENT, option_data=[{"code": 3, "data": "10.20.1.1", "csv_format": False},
                                         PRESENT["option_data"][1]])
    assert run_module(dhcp_subnet, changed)["changed"] is True


def test_check_mode_reports_settings_without_writing(run_module, fake_client):
    tree_with(fake_client, SERVED)
    result = run_module(dhcp_subnet, dict(PRESENT, lease_time=12), check_mode=True, diff=True)
    assert result["changed"] is True
    assert result["diff"]["after"]["lease_time"] == 12
    assert writes(fake_client) == []


def test_check_mode_promote_writes_nothing(run_module, fake_client):
    tree_with(fake_client)
    result = run_module(dhcp_subnet, {"subnet_id": 30, "server_group_id": 5}, check_mode=True)
    assert result["changed"] is True
    assert writes(fake_client) == []


def test_cannot_move_between_groups(run_module, fake_client):
    tree_with(fake_client, SERVED)
    result = run_module(dhcp_subnet, {"subnet_id": 30, "server_group_id": 6}, expect_fail=True)
    assert "cannot move a subnet between groups" in result["msg"]


def test_missing_ipam_subnet_fails(run_module, fake_client):
    tree_with(fake_client)
    result = run_module(dhcp_subnet, {"cidr": "10.99.0.0/24", "server_group_id": 5}, expect_fail=True)
    assert "ipam_subnet first" in result["msg"]


def test_approval_fail_mode_reports_request_id(run_module, fake_client):
    tree_with(fake_client)
    fake_client.on_write("PUT", "/ipam/subnets/30", ApprovalRequiredError(77, "Subnet creation request submitted"))
    result = run_module(dhcp_subnet, {"subnet_id": 30, "server_group_id": 5}, expect_fail=True)
    assert "Approval required (request 77)" in result["msg"]


def test_approval_wait_mode_waits_then_reads(run_module, fake_client):
    tree = tree_with(fake_client)

    def answer(_body):
        tree.dhcp[30] = dict(copy.deepcopy(SERVED), config={}, pools=[], optionData=[], clientClasses=[])
        raise ApprovalRequiredError(78, "submitted")
    fake_client.on_write("PUT", "/ipam/subnets/30", answer)
    result = run_module(dhcp_subnet, {"subnet_id": 30, "server_group_id": 5, "approval_mode": "wait"})
    assert result["changed"] is True
    assert ("await_approval", 78) in fake_client.calls


def test_demote_refuses_with_reservations_unless_forced(run_module, fake_client):
    tree = tree_with(fake_client, SERVED)
    fake_client.on_query("DhcpSubnetReservationCount", {"hostReservationsPaginated": {"total": 2}})
    fake_client.on_query("DhcpSubnetActiveLeaseCount", {"leasesPaginated": {"total": 0}})
    result = run_module(dhcp_subnet, {"subnet_id": 30, "state": "absent"}, expect_fail=True)
    assert "2 host reservation(s) and 0 active lease(s)" in result["msg"]
    fake_client.on_write("DELETE", "/ipam/networks/30/dhcp-config", lambda _b: tree.dhcp.pop(30) and {})
    assert run_module(dhcp_subnet, {"subnet_id": 30, "state": "absent", "force": True})["changed"] is True
    assert run_module(dhcp_subnet, {"subnet_id": 30, "state": "absent"})["changed"] is False


def test_invalid_pool_is_refused(run_module, fake_client):
    tree_with(fake_client, SERVED)
    result = run_module(dhcp_subnet, dict(PRESENT, pools=[{"pool": "10.20.1.200-10.20.1.100"}]), expect_fail=True)
    assert "must be a range" in result["msg"]
