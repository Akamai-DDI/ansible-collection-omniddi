# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

import copy

import pytest

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.common import normalize_fqdn
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import ApprovalRequiredError
from ansible_collections.akamai_ddi.omniddi.plugins.modules import dns_zone

VIEW = {"id": 1, "name": "internal"}
CREATE_ONLY = ("view_id", "name", "zone_type", "network_scope")


def zone(zone_id=30, name="corp.example.com", zone_type="ZoneType.PRIMARY", config=None, **extra):
    item = {"id": zone_id, "name": name, "zoneType": zone_type, "networkScope": "internal", "viewId": 1,
            "viewName": "internal", "recordsCount": 2, "createdOn": "2026-01-01T00:00:00",
            "updatedOn": "2026-01-01T00:00:00",
            "configJson": config if config is not None else {"ttl": "3600", "email": "hostmaster@corp.example.com"},
            "soa": {"ttl": 3600, "nttl": 300, "serial": 5, "refresh": 10800, "retry": 3600, "expire": 604800,
                    "primaryNameServer": "192.0.2.53"},
            "zoneTransferTsigKeyId": None, "dynamicDnsTsigKeyId": None, "secondarySyncTsigKeyId": None,
            "businessUnits": [{"id": 2}, {"id": 1}], "primaryBusinessUnit": {"id": 1}, "tags": None}
    item.update(extra)
    return item


class Backend:
    """Keeps zones in memory and answers the zone GraphQL and REST calls the module makes."""

    def __init__(self, client, zones=(), user_records=0, next_id=31):
        self.zones = dict((item["id"], copy.deepcopy(item)) for item in zones)
        self.user_records = user_records
        self.next_id = next_id
        client.on_query("Views", {"viewsPaginated": {"items": [VIEW], "total": 1, "hasMore": False}})
        client.on_query("Zones", self.list_zones)
        client.on_query("ZoneByID", lambda v: {"zoneById": copy.deepcopy(self.zones.get(v["id"]))})
        client.on_query("ZoneUserRecords", lambda v: {"recordsPaginated": {"total": self.user_records}})
        client.on_query("TagValues", {"tagValues": []})
        client.on_query("TagDefinitionsForType", {"tagDefinitionsForType": [{"id": 7, "name": "Environment", "level": "SPACE"}]})
        client.on_write("POST", "/zones/", self.create)
        for zone_id in list(self.zones) + [next_id]:
            client.on_write("PUT", "/zones/%d" % zone_id, self.updater(zone_id))
            client.on_write("DELETE", "/zones/%d" % zone_id, self.deleter(zone_id))

    def list_zones(self, variables):
        names = [f["value"] for f in variables["pagination"]["filters"] if f["field"] == "name"]
        items = [item for item in self.zones.values() if variables.get("viewId") in (None, item["viewId"])
                 and (not names or normalize_fqdn(item["name"]) == names[0])]
        return {"zonesPaginated": {"items": copy.deepcopy(items), "total": len(items), "hasMore": False}}

    def create(self, body):
        config = dict((key, value) for key, value in body.items() if key not in CREATE_ONLY)
        self.zones[self.next_id] = zone(self.next_id, body.get("name"), body["zone_type"], config,
                                        networkScope=body["network_scope"])
        return {"zone_id": self.next_id, "zone_name": body.get("name"), "correlation_id": "corr-zone",
                "sync_correlation_id": "corr-sync"}

    def updater(self, zone_id):
        def update(body):
            self.zones[zone_id]["configJson"].update(body)
            return {"zone_id": zone_id, "correlation_id": "corr-update"}
        return update

    def deleter(self, zone_id):
        def delete(body):
            self.zones.pop(zone_id, None)
            return {"correlation_id": "corr-delete"}
        return delete


ARGS = {"view": "internal", "name": "corp.example.com", "ttl": 3600, "email": "hostmaster@corp.example.com"}


def test_create_then_second_run_is_a_no_op(run_module, fake_client):
    Backend(fake_client)
    args = {"view": "internal", "name": "lab.example.com", "ttl": 3600}
    result = run_module(dns_zone, args)
    assert result["changed"] is True
    assert result["id"] == 31
    assert fake_client.writes_made() == [("write", "POST", "/zones/", {
        "view_id": 1, "zone_type": "Primary", "network_scope": "Internal", "name": "lab.example.com", "ttl": 3600})]
    assert ("await_write", "corr-zone") in fake_client.calls
    assert result["zone"]["zone_type"] == "Primary"

    fake_client.calls[:] = []
    again = run_module(dns_zone, args)
    assert again["changed"] is False
    assert fake_client.writes_made() == []


def test_update_sends_only_changed_fields(run_module, fake_client):
    Backend(fake_client, [zone()])
    result = run_module(dns_zone, dict(ARGS, ttl=7200))
    assert result["changed"] is True
    assert fake_client.writes_made() == [("write", "PUT", "/zones/30", {"ttl": 7200})]


def test_check_mode_create_and_update_make_no_writes(run_module, fake_client):
    Backend(fake_client, [zone()])
    created = run_module(dns_zone, {"view": "internal", "name": "new.example.com"}, check_mode=True)
    updated = run_module(dns_zone, dict(ARGS, refresh=3600), check_mode=True)
    assert created["changed"] is True
    assert updated["changed"] is True
    assert fake_client.writes_made() == []


def test_diff_shows_before_and_after(run_module, fake_client):
    Backend(fake_client, [zone()])
    result = run_module(dns_zone, dict(ARGS, ttl=600), diff=True)
    assert result["diff"]["before"]["ttl"] == 3600
    assert result["diff"]["after"]["ttl"] == 600


@pytest.mark.parametrize("extra", [
    {"name": "CORP.Example.com."},
    {"primary_name_server": "::ffff:192.0.2.53"},
    {"business_unit_ids": [1, 2]},
    {"enable_dnssec": False},
])
def test_equivalent_values_are_no_ops(run_module, fake_client, extra):
    Backend(fake_client, [zone()])
    assert run_module(dns_zone, dict(ARGS, **extra))["changed"] is False
    assert fake_client.writes_made() == []


def test_primary_business_unit_change_is_sent(run_module, fake_client):
    Backend(fake_client, [zone()])
    run_module(dns_zone, dict(ARGS, business_unit_ids=[2, 1]))
    assert fake_client.writes_made() == [("write", "PUT", "/zones/30", {"business_unit_ids": [2, 1]})]


def test_replace_only_options_fail_instead_of_changing(run_module, fake_client):
    Backend(fake_client, [zone()])
    result = run_module(dns_zone, dict(ARGS, zone_type="Secondary", primary_servers=[{"ip": "192.0.2.1"}]),
                        expect_fail=True)
    assert "cannot be changed on an existing zone" in result["msg"]
    assert "zone_type" in result["msg"]
    assert fake_client.writes_made() == []


def test_reverse_zone_is_found_by_derived_name(run_module, fake_client):
    reverse = zone(40, "2.0.192.in-addr.arpa", "Reverse", {"protocol": "ipv4", "cidr": "192.0.2.0/24"})
    Backend(fake_client, [reverse])
    args = {"view": "internal", "zone_type": "Reverse", "protocol": "IPv4", "cidr": "192.0.2.5/24"}
    result = run_module(dns_zone, args)
    assert result["changed"] is False
    assert result["id"] == 40


def test_delete_refuses_zone_with_user_records(run_module, fake_client):
    Backend(fake_client, [zone()], user_records=3)
    result = run_module(dns_zone, {"view": "internal", "name": "corp.example.com", "state": "absent"},
                        expect_fail=True)
    assert "3 record(s)" in result["msg"]
    assert fake_client.writes_made() == []


def test_force_delete_and_already_absent(run_module, fake_client):
    backend = Backend(fake_client, [zone()], user_records=3)
    args = {"view": "internal", "name": "corp.example.com", "state": "absent", "force": True}
    result = run_module(dns_zone, args)
    assert result["changed"] is True
    assert fake_client.writes_made() == [("write", "DELETE", "/zones/30", None)]
    assert not backend.zones

    fake_client.calls[:] = []
    assert run_module(dns_zone, args)["changed"] is False
    assert fake_client.writes_made() == []


def test_check_mode_delete_makes_no_writes(run_module, fake_client):
    Backend(fake_client, [zone()])
    result = run_module(dns_zone, {"view": "internal", "name": "corp.example.com", "state": "absent"},
                        check_mode=True)
    assert result["changed"] is True
    assert fake_client.writes_made() == []


def test_approval_fail_mode_reports_request_id(run_module, fake_client):
    Backend(fake_client)

    def needs_approval(body):
        raise ApprovalRequiredError(88, "Zone creation request submitted for approval (request ID: 88)")

    fake_client.on_write("POST", "/zones/", needs_approval)
    result = run_module(dns_zone, {"view": "internal", "name": "lab.example.com"}, expect_fail=True)
    assert "request 88" in result["msg"]


def test_approval_wait_mode_waits_for_the_delete(run_module, fake_client):
    Backend(fake_client, [zone()])

    def needs_approval(body):
        raise ApprovalRequiredError(89, "Zone deletion submitted for approval (request ID: 89)")

    fake_client.on_write("DELETE", "/zones/30", needs_approval)
    result = run_module(dns_zone, {"view": "internal", "name": "corp.example.com", "state": "absent",
                                   "approval_mode": "wait"})
    assert result["changed"] is True
    assert ("await_approval", 89) in fake_client.calls


def test_tags_in_check_mode_report_change_without_writing(run_module, fake_client):
    Backend(fake_client, [zone()])
    result = run_module(dns_zone, dict(ARGS, tags={"Environment": "prod"}), check_mode=True, diff=True)
    assert result["changed"] is True
    assert result["diff"]["after"]["tags"] == {"Environment": "prod"}
    assert fake_client.writes_made() == []


@pytest.mark.parametrize("args, message", [
    ({"zone_type": "Forward"}, "requires at least one entry in nameservers"),
    ({"protocol": "IPv4", "cidr": "192.0.2.0/24"}, "protocol and cidr only apply to a Reverse zone"),
    ({"zone_type": "Reverse", "protocol": "IPv6", "cidr": "192.0.2.0/24"}, "does not match protocol"),
    ({"zone_type": "Reverse", "protocol": "IPv4", "cidr": "192.0.2.0/20"}, "needs a /8, /16, /24 or /32"),
    ({"name": "bad_label.example.com"}, "invalid label"),
    ({"refresh": 10}, "refresh must be between 300"),
    ({"primary_name_server": "not-an-ip"}, "not a valid IPv4 or IPv6 address"),
])
def test_validation(run_module, fake_client, args, message):
    Backend(fake_client)
    result = run_module(dns_zone, dict({"view": "internal", "name": "lab.example.com"}, **args), expect_fail=True)
    assert message in result["msg"]
    assert fake_client.writes_made() == []


def test_unknown_tag_fails_in_check_mode_before_any_write(run_module, fake_client):
    Backend(fake_client, [zone()])
    result = run_module(dns_zone, dict(ARGS, tags={"Typo": "x"}), check_mode=True, expect_fail=True)
    assert "Typo" in result["msg"]
    assert fake_client.writes_made() == []


def test_unknown_tag_fails_before_creating_the_zone(run_module, fake_client):
    Backend(fake_client)
    result = run_module(dns_zone, dict(ARGS, tags={"Typo": "x"}), expect_fail=True)
    assert "Typo" in result["msg"]
    assert fake_client.writes_made() == []
