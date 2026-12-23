# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

import pytest

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils import dns, dns_records, dns_zones
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import ConfigError, NotFoundError
from ansible_collections.akamai_ddi.omniddi.tests.unit.plugins.modules.harness import FakeClient

VIEWS = {"viewsPaginated": {"items": [{"id": 1, "name": "internal"}], "total": 1, "hasMore": False}}
TWO_ZONES = {"zonesPaginated": {"items": [
    {"id": 10, "name": "corp.example.com", "viewId": 1, "viewName": "internal"},
    {"id": 20, "name": "corp.example.com.", "viewId": 2, "viewName": "external"},
], "total": 2, "hasMore": False}}
EMPTY_RECORDS = {"recordsPaginated": {"items": [], "total": 0, "hasMore": False}}


def records_sent(client):
    return [call[2] for call in client.calls if call[1] == "Records"]


def test_list_records_passes_tag_filters_and_spans_same_named_zones():
    client = FakeClient()
    client.on_query("Zones", TWO_ZONES)
    client.on_query("Records", EMPTY_RECORDS)
    tag_filter = {"field": "tag.Environment", "operator": "EQ", "value": "prod"}
    assert dns.list_records(client, zone="corp.example.com", record_types=["cname"], tag_filters=[tag_filter]) == []
    sent = records_sent(client)[0]
    assert "zoneId" not in sent
    assert sent["pagination"]["filters"] == [
        {"field": "zone_id", "operator": "IN", "values": [10, 20]},
        tag_filter,
        {"field": "type", "operator": "IN", "values": ["CNAME"]},
    ]


def test_list_records_by_view_only_filters_on_view_name():
    client = FakeClient()
    client.on_query("Records", EMPTY_RECORDS)
    dns.list_records(client, view="internal", name="WWW")
    assert records_sent(client)[0]["pagination"]["filters"] == [
        {"field": "viewName", "operator": "EQ", "value": "internal", "caseInsensitive": False},
        {"field": "name", "operator": "EQ", "value": "www"},
    ]


def test_list_records_returns_nothing_for_unknown_zone_or_view():
    client = FakeClient()
    client.on_query("Views", {"viewsPaginated": {"items": [], "total": 0, "hasMore": False}})
    client.on_query("Zones", {"zonesPaginated": {"items": [], "total": 0, "hasMore": False}})
    assert dns.list_records(client, zone="missing.example.com") == []
    assert dns.list_records(client, view="nope", zone="corp.example.com") == []
    assert records_sent(client) == []


def test_list_records_drops_inactive_and_mismatched_rows():
    client = FakeClient()
    rows = [{"id": 2, "name": "www", "type": "A", "isActive": False, "zoneName": "corp.example.com"},
            {"id": 1, "name": "WWW", "type": "a", "isActive": True, "zoneName": "corp.example.com", "data": "192.0.2.1"},
            {"id": 3, "name": "mail", "type": "A", "isActive": True, "zoneName": "corp.example.com"}]
    client.on_query("Records", {"recordsPaginated": {"items": rows, "total": 3, "hasMore": False}})
    found = dns.list_records(client, zone_id=10, record_types=["A"], name="www")
    assert [(item["id"], item["values"], item["rdata"], item["fqdn"]) for item in found] == [
        (1, ["192.0.2.1"], ["192.0.2.1"], "www.corp.example.com")]


def test_tag_filters_from_mapping():
    assert dns.tag_filters({"Owner": "ops", "Tier": 1}) == [
        {"field": "tag.Owner", "operator": "EQ", "value": "ops"},
        {"field": "tag.Tier", "operator": "EQ", "value": "1"},
    ]


def test_resolve_zone_reports_ambiguous_names():
    client = FakeClient()
    client.on_query("Zones", TWO_ZONES)
    with pytest.raises(NotFoundError, match="several views"):
        dns.resolve_zone(client, "corp.example.com")


@pytest.mark.parametrize("name, zone, expected", [
    ("", None, "@"),
    (" WWW ", None, "www"),
    ("www.", None, "www."),
    ("www.Corp.Example.com.", "corp.example.com", "www"),
    ("corp.example.com.", "corp.example.com.", "@"),
    ("www.other.com.", "corp.example.com", "www.other.com."),
])
def test_normalize_record_name(name, zone, expected):
    assert dns_records.normalize_record_name(name, zone) == expected


def test_record_to_result_renders_srv_and_caa_values():
    srv = dns.record_to_result({"id": 1, "type": "srv", "name": "_sip._tcp", "zoneName": "corp.example.com",
                                "data": [{"priority": 10, "weight": 60, "port": 5060, "target": "sip1."}]})
    assert srv["rdata"] == ["10 60 5060 sip1."]
    assert srv["srv"] == [{"priority": 10, "weight": 60, "port": 5060, "host": "sip1."}]
    caa = dns.record_to_result({"id": 2, "type": "CAA", "name": "@", "zoneName": "corp.example.com",
                                "data": {"flags": 0, "tag": "issue", "val": "ca.example.net"}})
    assert caa["rdata"] == ['0 issue "ca.example.net"']
    assert caa["fqdn"] == "corp.example.com"


def test_removal_body_keeps_flags_of_remaining_values():
    dto = {"values": [{"value": "a.example.", "enabled": True}, {"value": "b.example.", "enabled": False},
                      {"value": "c.example.", "enabled": True}]}
    assert dns_records.removal_body("NS", ["A.EXAMPLE"], dto) == {
        "data": ["b.example.", "c.example."], "enabled_flags": [False, True]}
    assert dns_records.removal_body("NS", ["z.example."], dto) is None
    assert dns_records.removal_body("NS", ["a.example", "b.example", "c.example"], dto) == {}


def test_update_body_keeps_disabled_values_when_not_managed():
    dto = {"name": "www", "ttl": 300, "values": [{"value": "192.0.2.1", "enabled": False},
                                                 {"value": "192.0.2.2", "enabled": True}]}
    params = {"values": ["192.0.2.1", "192.0.2.2", "192.0.2.3"]}
    assert dns_records.update_body(params, "A", "www", dto) == {
        "data": ["192.0.2.1", "192.0.2.2", "192.0.2.3"], "enabled_flags": [False, True, True]}


def test_aaaa_values_compare_in_canonical_form():
    dto = {"name": "www", "values": [{"value": "2001:db8::1", "enabled": True}]}
    assert dns_records.update_body({"values": ["2001:DB8:0:0::1"]}, "AAAA", "www", dto) == {}


def test_invalid_json_data_is_refused():
    with pytest.raises(ConfigError, match="not valid JSON"):
        dns_records.validate_record({"data": "{nope"}, "TLSA")


@pytest.mark.parametrize("protocol, cidr, expected", [
    ("IPv4", "10.0.0.0/8", "10.in-addr.arpa"),
    ("IPv4", "192.0.2.77/24", "2.0.192.in-addr.arpa"),
    ("IPv4", "192.0.2.1/32", None),
    ("IPv6", "2001:db8::/32", "8.b.d.0.1.0.0.2.ip6.arpa"),
])
def test_reverse_name(protocol, cidr, expected):
    assert dns_zones.reverse_name(protocol, cidr) == expected


def test_zone_update_body_compares_primary_servers_by_address_and_port():
    current = {"primary_servers": [{"ip": "192.0.2.1", "port": 53, "tsig_key_id": 4}]}
    same = {"primary_servers": [{"ip": "::ffff:192.0.2.1", "port": 53, "tsig_key_id": None}]}
    moved = {"primary_servers": [{"ip": "192.0.2.1", "port": 5353, "tsig_key_id": 4}]}
    assert dns_zones.update_body(same, current) == {}
    assert dns_zones.update_body(moved, current) == {"primary_servers": [
        {"ip": "192.0.2.1", "port": 5353, "secure_sync": True, "tsig_key_id": 4}]}


def test_zone_matchers_accept_string_ids():
    assert dns_zones.zone_create_match(1, "corp.example.com", None)({"view_id": "1", "name": "Corp.Example.com."})
    assert dns_zones.zone_create_match(1, None, "192.0.2.0/24")({"view_id": 1, "cidr": "192.0.2.0/24"})
    assert dns_zones.zone_delete_match(30)({"delete": {"id": "30"}})
    assert not dns_zones.zone_update_match(30)({"zone_id": 31})


def test_cname_ttl_update_resends_the_target():
    dto = {"name": "www", "ttl": 3600, "data": {"values": ["web.example.test."], "value_meta": [{"enabled": True}]}}
    params = {"ttl": 600, "values": ["web.example.test."]}
    assert dns_records.update_body(params, "CNAME", "www", dto) == {"ttl": 600, "data": "web.example.test."}
    assert dns_records.update_body({"ttl": 600}, "CNAME", "www", dto) == {"ttl": 600, "data": "web.example.test."}
    assert dns_records.update_body({"ttl": 3600, "values": ["web.example.test."]}, "CNAME", "www", dto) == {}
    a_dto = {"name": "web", "ttl": 3600, "data": ["192.0.2.1"]}
    assert dns_records.update_body({"ttl": 600, "values": ["192.0.2.1"]}, "A", "web", a_dto) == {"ttl": 600}
