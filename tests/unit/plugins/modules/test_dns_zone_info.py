# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

from ansible_collections.akamai_ddi.omniddi.plugins.modules import dns_zone_info

ZONES = {"zonesPaginated": {"items": [
    {"id": 31, "name": "Lab.Example.com", "zoneType": "Forward", "networkScope": "EXTERNAL", "viewId": 1,
     "viewName": "internal", "configJson": '{"nameservers": ["198.51.100.53", {"ip": "198.51.100.54"}]}',
     "soa": None, "businessUnits": [], "primaryBusinessUnit": None, "tags": {"Environment": "prod"}},
    {"id": 30, "name": "corp.example.com", "zoneType": "ZoneType.SECONDARY", "networkScope": "internal",
     "viewId": 1, "viewName": "internal", "secondarySyncTsigKeyId": 4,
     "configJson": {"primary_servers": ["192.0.2.1", {"ip": "192.0.2.2", "port": "5353", "secure_sync": True}],
                    "dynamic_dns": {"enable": True}, "refresh": "10800.0"},
     "soa": {"ttl": 3600, "refresh": 7200}, "businessUnits": [{"id": 2}], "primaryBusinessUnit": {"id": 1}},
], "total": 2, "hasMore": False}}
VIEWS = {"viewsPaginated": {"items": [{"id": 1, "name": "internal"}], "total": 1, "hasMore": False}}


def test_lists_zones_with_parsed_settings(run_module, fake_client):
    fake_client.on_query("Zones", ZONES)
    result = run_module(dns_zone_info, {})
    corp, lab = result["zones"]
    assert corp["zone_type"] == "Secondary"
    assert corp["network_scope"] == "Internal"
    assert corp["refresh"] == 10800
    assert corp["ttl"] == 3600
    assert corp["enable_dynamic_dns"] is True
    assert corp["enable_dnssec"] is False
    assert corp["secure_sync"] is True
    assert corp["primary_servers"] == [{"ip": "192.0.2.1", "port": 53, "tsig_key_id": None},
                                       {"ip": "192.0.2.2", "port": 5353, "tsig_key_id": 4}]
    assert corp["business_unit_ids"] == [1, 2]
    assert lab["network_scope"] == "External"
    assert lab["nameservers"] == ["198.51.100.53", "198.51.100.54"]


def test_view_name_and_tags_narrow_the_query(run_module, fake_client):
    fake_client.on_query("Views", VIEWS)
    fake_client.on_query("Zones", ZONES)
    result = run_module(dns_zone_info, {"view": "internal", "name": "LAB.example.com.", "tags": {"Environment": "prod"}})
    assert [zone["id"] for zone in result["zones"]] == [31]
    sent = [call for call in fake_client.calls if call[1] == "Zones"][0][2]
    assert sent["viewId"] == 1
    assert sent["pagination"]["filters"] == [
        {"field": "tag.Environment", "operator": "EQ", "value": "prod"},
        {"field": "name", "operator": "EQ", "value": "lab.example.com"},
    ]


def test_unknown_view_returns_no_zones(run_module, fake_client):
    fake_client.on_query("Views", {"viewsPaginated": {"items": [], "total": 0, "hasMore": False}})
    assert run_module(dns_zone_info, {"view": "nope"})["zones"] == []
