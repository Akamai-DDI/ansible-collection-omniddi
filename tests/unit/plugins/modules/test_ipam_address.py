# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

import pytest

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils import ipam_addresses
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import APIError, TransportError
from ansible_collections.akamai_ddi.omniddi.plugins.modules import ipam_address
from ansible_collections.akamai_ddi.omniddi.tests.unit.plugins.modules.ipam_fakes import (
    Tree,
    node,
    warnings_seen,
    writes,
)

WEB = node(30, "SUBNET", 1, "10.20.1.0/24", "web")
V6 = node(31, "SUBNET", 2, "2001:db8::/64", "v6")


class Addresses:
    def __init__(self, client, rows=()):
        self.rows = [dict(row) for row in rows]
        self.next_id = 500
        client.on_query("IpamAddresses", self.search)
        client.on_query("IpamAddressById", lambda v: {"unifiedIp": next(
            (row for row in self.rows if row["id"] == v["id"]), None)})

    def search(self, variables):
        text = variables["pagination"]["search"].lower()
        scope = (variables.get("scope") or {}).get("scopeNodeId")
        items = [row for row in self.rows if (scope is None or row["subnetId"] == scope)
                 and (text in row["ipAddress"].lower() or text in (row["hostname"] or "").lower())]
        return {"managedIpsPaginated": {"items": items, "hasMore": False}}

    def take(self, address, hostname, subnet_id=30):
        self.next_id += 1
        row = {"id": self.next_id, "ipAddress": address, "status": "USED", "hostname": hostname, "subnetId": subnet_id}
        self.rows.append(row)
        return row


def allocator(store, address="10.20.1.10"):
    def answer(body):
        row = store.take(address, body["name"])
        return {"address": address, "record_id": row["id"], "status": "Used", "name": body["name"],
                "subnet": {"id": 30, "cidr": "10.20.1.0/24"}}
    return answer


@pytest.fixture(autouse=True)
def fast_retries(monkeypatch):
    monkeypatch.setattr(ipam_addresses, "BUSY_INTERVAL", (0.01, 0.01))


def test_allocates_once_and_reuses_on_rerun(run_module, fake_client):
    Tree(fake_client, WEB)
    store = Addresses(fake_client)
    fake_client.on_write("POST", "/ipam/next-free-ip/allocate", allocator(store), 201)
    args = {"subnet_cidr": "10.20.1.0/24", "name": "web-01.example.com."}
    first = run_module(ipam_address, args)
    assert first["changed"] is True
    assert first["address"]["ip_address"] == "10.20.1.10"
    assert writes(fake_client)[0][3] == {"subnet_id": 30, "name": "web-01.example.com."}
    second = run_module(ipam_address, dict(args, name="WEB-01.example.com"))
    assert second["changed"] is False
    assert second["id"] == first["id"]
    assert len(writes(fake_client)) == 1


def test_check_mode_previews_free_address(run_module, fake_client):
    Tree(fake_client, WEB)
    Addresses(fake_client)
    fake_client.on_get("/ipam/next-free-ip", {"subnet": {"id": 30}, "addresses": ["10.20.1.11"]})
    result = run_module(ipam_address, {"subnet_id": 30, "name": "web-02", "exclude": ["10.20.1.10"]},
                        check_mode=True, diff=True)
    assert result["changed"] is True
    assert result["address"]["ip_address"] == "10.20.1.11"
    assert fake_client.calls[-1][2] == {"subnet_id": 30, "count": 1, "exclude": ["10.20.1.10"]}
    assert writes(fake_client) == []


def test_busy_is_retried(run_module, fake_client):
    Tree(fake_client, WEB)
    store = Addresses(fake_client)
    attempts = []

    def answer(body):
        attempts.append(body)
        if len(attempts) < 3:
            raise APIError(503, "POST", "/ipam/next-free-ip/allocate", "busy", "ALLOCATION_BUSY", structured=True)
        return allocator(store)(body)
    fake_client.on_write("POST", "/ipam/next-free-ip/allocate", answer)
    assert run_module(ipam_address, {"subnet_id": 30, "name": "web-03"})["changed"] is True
    assert len(attempts) == 3


def test_no_free_ip_fails(run_module, fake_client):
    Tree(fake_client, WEB)
    Addresses(fake_client)
    fake_client.on_write("POST", "/ipam/next-free-ip/allocate", APIError(
        409, "POST", "/ipam/next-free-ip/allocate", "full", "NO_FREE_IP", structured=True))
    result = run_module(ipam_address, {"subnet_id": 30, "name": "web-04"}, expect_fail=True)
    assert "No free address in subnet 30" in result["msg"]


def test_ambiguous_failure_adopts_single_new_address(run_module, fake_client):
    Tree(fake_client, WEB)
    store = Addresses(fake_client)

    def answer(body):
        store.take("10.20.1.12", body["name"])
        raise TransportError("POST /ipam/next-free-ip/allocate failed: reset")
    fake_client.on_write("POST", "/ipam/next-free-ip/allocate", answer)
    result = run_module(ipam_address, {"subnet_id": 30, "name": "web-05"})
    assert result["address"]["ip_address"] == "10.20.1.12"
    assert any("Adopted address 10.20.1.12" in warning for warning in warnings_seen())


def test_ambiguous_failure_without_new_address_fails(run_module, fake_client):
    Tree(fake_client, WEB)
    Addresses(fake_client)
    fake_client.on_write("POST", "/ipam/next-free-ip/allocate", TransportError("reset"))
    result = run_module(ipam_address, {"subnet_id": 30, "name": "web-06"}, expect_fail=True)
    assert "may have been allocated" in result["msg"]


def test_records_static_ipv6_address_idempotently(run_module, fake_client):
    Tree(fake_client, V6)
    store = Addresses(fake_client)

    def answer(body):
        row = store.take("2001:db8::5", body.get("hostname"), 31)
        return {"id": row["id"], "ip": "2001:db8::5", "subnet_id": 31, "status": "Used", "hostname": "db"}
    fake_client.on_write("POST", "/ipam/addresses", answer, 201)
    args = {"subnet_cidr": "2001:DB8::/64", "ip_address": "2001:DB8:0::5", "name": "db"}
    first = run_module(ipam_address, args)
    assert first["changed"] is True
    assert writes(fake_client)[0][3] == {"subnet_id": 31, "ip_address": "2001:db8::5", "hostname": "db"}
    assert first["address"]["ip_address"] == "2001:db8::5"
    assert run_module(ipam_address, args)["changed"] is False
    assert len(writes(fake_client)) == 1


def test_absent_is_a_no_op_with_warning(run_module, fake_client):
    Tree(fake_client, WEB)
    Addresses(fake_client, [{"id": 9, "ipAddress": "10.20.1.10/24", "status": "USED", "hostname": "old",
                             "subnetId": 30}])
    result = run_module(ipam_address, {"subnet_id": 30, "name": "old", "state": "absent"})
    assert result["changed"] is False
    assert result["address"]["ip_address"] == "10.20.1.10"
    assert result["address"]["status"] == "Used"
    assert any("no API to release" in warning for warning in warnings_seen())
    assert writes(fake_client) == []


def test_unknown_subnet_fails(run_module, fake_client):
    Tree(fake_client)
    result = run_module(ipam_address, {"subnet_cidr": "10.99.0.0/24", "name": "x"}, expect_fail=True)
    assert "No IPAM subnet matches" in result["msg"]


def test_invalid_ip_fails(run_module, fake_client):
    Tree(fake_client, WEB)
    result = run_module(ipam_address, {"subnet_id": 30, "ip_address": "10.20.1.300"}, expect_fail=True)
    assert "is not an IP address" in result["msg"]
