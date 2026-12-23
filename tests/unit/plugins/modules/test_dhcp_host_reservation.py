# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

import copy

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import ApprovalRequiredError
from ansible_collections.akamai_ddi.omniddi.plugins.modules import dhcp_host_reservation
from ansible_collections.akamai_ddi.omniddi.tests.unit.plugins.modules.ipam_fakes import (
    Tree,
    node,
    tag_writes,
    writes,
)

PRINTER = {"id": 70, "name": "printer", "subnet_id": 30, "server_group_id": 5, "identifier_type": "MAC_ADDRESS",
           "identifier": "00:1a:2b:3c:4d:5e", "ip_address": "10.20.1.20", "is_dhcp6": False,
           "subnet": "10.20.1.0/24", "description": None}
ARGS = {"name": "printer", "ip_address": "10.20.1.20", "identifier_type": "Mac Address",
        "identifier": "00-1A-2B-3C-4D-5E"}


class Reservations:
    def __init__(self, client, *rows):
        self.tree = Tree(client, node(30, "SUBNET", 1, "10.20.1.0/24", "web"))
        self.rows = {row["id"]: copy.deepcopy(row) for row in rows}
        client.on_query("HostReservationById", lambda v: {"hostReservationById": copy.deepcopy(
            self.rows.get(v["id"]))})
        client.on_query("HostReservations", self.page)

    def page(self, variables):
        items = list(self.rows.values())
        for item in (variables.get("pagination") or {}).get("filters") or []:
            items = [row for row in items if str(row.get(item["field"])) == str(item["value"])]
        return {"hostReservationsPaginated": {"items": copy.deepcopy(items), "total": len(items), "hasMore": False}}

    def create(self, body):
        row = dict(PRINTER, id=71, name=body["name"], ip_address=body["ip_address"],
                   identifier=body.get("identifier"), description=body.get("description"))
        self.rows[71] = row
        return dict(row, correlation_id="c-create")


def test_creates_reservation_with_tags(run_module, fake_client):
    store = Reservations(fake_client)
    fake_client.on_write("POST", "/dhcp/reservations", store.create, 201)
    args = dict(ARGS, options=[{"code": 12, "data": "printer"}], tags={"Environment": "prod"})
    result = run_module(dhcp_host_reservation, args)
    assert result["changed"] is True
    assert writes(fake_client, "POST")[0][3] == {
        "name": "printer", "ip_address": "10.20.1.20", "identifier_type": "Mac Address",
        "identifier": "00-1A-2B-3C-4D-5E", "options": [{"code": 12, "data": "printer"}]}
    assert ("await_write", "c-create") in fake_client.calls
    assert tag_writes(fake_client)[0][3]["object_type"] == "HOST_RESERVATION"
    assert result["reservation"]["mac_address"] == "00:1a:2b:3c:4d:5e"
    assert result["reservation"]["tags"] == {"Environment": "prod"}


def test_second_run_is_a_no_op_with_mac_spelling(run_module, fake_client):
    Reservations(fake_client, PRINTER)
    result = run_module(dhcp_host_reservation, ARGS)
    assert result["changed"] is False
    assert result["reservation"]["identifier_type"] == "Mac Address"
    assert writes(fake_client) == []


def test_refuses_address_held_by_another_reservation(run_module, fake_client):
    Reservations(fake_client, PRINTER)
    fake_client.on_write("POST", "/dhcp/reservations", {})
    result = run_module(dhcp_host_reservation, dict(ARGS, name="scanner"), expect_fail=True)
    assert 'Host reservation "printer" (id 70) already holds 10.20.1.20' in result["msg"]
    assert writes(fake_client) == []


def test_updates_only_changed_fields(run_module, fake_client):
    store = Reservations(fake_client, PRINTER)
    fake_client.on_write("PUT", "/dhcp/reservations/70",
                         lambda body: store.rows[70].update(body) or {"correlation_id": "c-update"})
    result = run_module(dhcp_host_reservation, dict(ARGS, ip_address="10.20.1.21", description="3rd floor"),
                        diff=True)
    assert result["changed"] is True
    assert writes(fake_client, "PUT")[0][3] == {"ip_address": "10.20.1.21", "description": "3rd floor"}
    assert result["diff"]["before"]["ip_address"] == "10.20.1.20"
    assert result["diff"]["after"]["ip_address"] == "10.20.1.21"


def test_check_mode_writes_nothing(run_module, fake_client):
    Reservations(fake_client, PRINTER)
    result = run_module(dhcp_host_reservation, dict(ARGS, identifier="00:1a:2b:3c:4d:5f"), check_mode=True,
                        diff=True)
    assert result["changed"] is True
    assert result["diff"]["after"]["identifier"] == "00:1a:2b:3c:4d:5f"
    assert writes(fake_client) == []


def test_check_mode_create_writes_nothing(run_module, fake_client):
    Reservations(fake_client)
    result = run_module(dhcp_host_reservation, dict(ARGS, tags={"Environment": "prod"}), check_mode=True)
    assert result["changed"] is True
    assert result["reservation"]["tags"] == {"Environment": "prod"}
    assert writes(fake_client) == []


def test_cannot_move_subnet(run_module, fake_client):
    Reservations(fake_client, PRINTER)
    result = run_module(dhcp_host_reservation, dict(ARGS, subnet_id=31), expect_fail=True)
    assert "cannot move" in result["msg"]


def test_invalid_mac_is_refused(run_module, fake_client):
    Reservations(fake_client)
    result = run_module(dhcp_host_reservation, dict(ARGS, identifier="00:1a:2b"), expect_fail=True)
    assert "not a valid Mac Address" in result["msg"]


def test_approval_fail_mode_reports_request_id(run_module, fake_client):
    Reservations(fake_client)
    fake_client.on_write("POST", "/dhcp/reservations", ApprovalRequiredError(91, "submitted (request ID: 91)"))
    result = run_module(dhcp_host_reservation, ARGS, expect_fail=True)
    assert "request 91" in result["msg"]


def test_approval_wait_mode_resolves_id_by_name(run_module, fake_client):
    store = Reservations(fake_client)

    def answer(body):
        store.create(body)
        raise ApprovalRequiredError(92, "submitted")
    fake_client.on_write("POST", "/dhcp/reservations", answer)
    result = run_module(dhcp_host_reservation, dict(ARGS, approval_mode="wait"))
    assert ("await_approval", 92) in fake_client.calls
    assert result["id"] == 71


def test_deletes_and_is_idempotent(run_module, fake_client):
    store = Reservations(fake_client, PRINTER)
    fake_client.on_write("DELETE", "/dhcp/reservations/70", lambda _b: store.rows.pop(70) and None, 204)
    assert run_module(dhcp_host_reservation, {"name": "printer", "state": "absent"})["changed"] is True
    assert run_module(dhcp_host_reservation, {"name": "printer", "state": "absent"})["changed"] is False
    assert len(writes(fake_client, "DELETE")) == 1


def test_ipv6_address_spelling_is_equal(run_module, fake_client):
    Reservations(fake_client, dict(PRINTER, ip_address="2001:db8::20", identifier_type="DUID",
                                   identifier="00:01:00:01:aa", is_dhcp6=True))
    result = run_module(dhcp_host_reservation, {"name": "printer", "ip_address": "2001:DB8:0::20",
                                                "identifier_type": "DUID", "identifier": "00:01:00:01:AA"})
    assert result["changed"] is False
