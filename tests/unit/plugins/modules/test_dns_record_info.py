# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

from ansible_collections.akamai_ddi.omniddi.plugins.modules import dns_record_info

VIEWS = {"viewsPaginated": {"items": [{"id": 1, "name": "internal"}], "total": 1, "hasMore": False}}
ZONES = {"zonesPaginated": {"items": [{"id": 10, "name": "corp.example.com", "viewId": 1, "viewName": "internal"}],
                            "total": 1, "hasMore": False}}
RECORD = {"id": 55, "zoneId": 10, "name": "www", "type": "A", "ttl": None, "effectiveTtl": 3600,
          "data": ["192.0.2.10", "192.0.2.11"], "zoneName": "corp.example.com", "viewId": 1, "viewName": "internal",
          "isActive": True, "isAutoCreated": False, "recordSetOrdering": "", "tags": {"Environment": "prod"},
          "values": [{"value": "192.0.2.10", "enabled": True, "index": 0},
                     {"value": "192.0.2.11", "enabled": False, "index": 1}]}


def test_lists_records_of_a_zone_filtered_by_type_and_tags(run_module, fake_client):
    fake_client.on_query("Views", VIEWS)
    fake_client.on_query("Zones", ZONES)
    fake_client.on_query("Records", {"recordsPaginated": {"items": [RECORD], "total": 1, "hasMore": False}})
    result = run_module(dns_record_info, {"view": "internal", "zone": "corp.example.com", "type": ["a"],
                                          "tags": {"Environment": "prod"}})
    record = result["records"][0]
    assert record["fqdn"] == "www.corp.example.com"
    assert record["rdata"] == ["192.0.2.10", "192.0.2.11"]
    assert record["disabled_values"] == ["192.0.2.11"]
    assert record["enabled"] is True
    assert record["ttl"] == 3600
    assert record["record_set_ordering"] is None
    assert record["tags"] == {"Environment": "prod"}
    sent = [call for call in fake_client.calls if call[1] == "Records"][0][2]
    assert sent["zoneId"] == 10
    assert sent["pagination"]["filters"] == [
        {"field": "tag.Environment", "operator": "EQ", "value": "prod"},
        {"field": "type", "operator": "IN", "values": ["A"]},
    ]


def test_apex_name_also_matches_records_without_a_name(run_module, fake_client):
    apex = dict(RECORD, id=56, name=None, type="MX", values=None,
                data=[{"preference": 10, "exchange": "mx1.corp.example.com."}])
    answers = [{"recordsPaginated": {"items": [], "total": 0, "hasMore": False}},
               {"recordsPaginated": {"items": [apex], "total": 1, "hasMore": False}}]
    fake_client.on_query("Records", lambda variables: answers.pop(0))
    result = run_module(dns_record_info, {"zone_id": 10, "name": "@"})
    assert [record["fqdn"] for record in result["records"]] == ["corp.example.com"]
    assert result["records"][0]["rdata"] == ["10 mx1.corp.example.com."]
    assert result["records"][0]["mx"] == [{"preference": 10, "exchange": "mx1.corp.example.com."}]


def test_by_id_skips_inactive_records(run_module, fake_client):
    fake_client.on_query("RecordById", {"recordById": dict(RECORD, isActive=False)})
    assert run_module(dns_record_info, {"id": 55})["records"] == []
