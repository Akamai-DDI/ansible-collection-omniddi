# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

import copy

import pytest
from ansible.module_utils import basic

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import (
    APIError,
    ApprovalRequiredError,
    GraphQLError,
)
from ansible_collections.akamai_ddi.omniddi.plugins.modules import dns_record

VIEW = {"id": 1, "name": "internal"}
ZONE = {"id": 10, "name": "corp.example.com", "viewId": 1, "viewName": "internal"}
TAG_DEFINITIONS = {"tagDefinitionsForType": [
    {"id": 7, "level": "SPACE", "name": "Environment", "dataType": "STRING", "multiValue": False}]}


def record(record_id=55, name="www", rtype="A", values=("192.0.2.10", "192.0.2.11"), active=True, **extra):
    item = {"id": record_id, "zoneId": 10, "name": name, "type": rtype, "ttl": 300, "effectiveTtl": 300,
            "data": list(values), "zoneName": "corp.example.com", "viewId": 1, "viewName": "internal",
            "isActive": active, "isAutoCreated": False, "recordSetOrdering": None, "tags": None,
            "values": [{"value": value, "enabled": True, "index": i} for i, value in enumerate(values)]}
    item.update(extra)
    return item


class Backend:
    """Keeps record sets in memory and answers the record GraphQL and REST calls the module makes."""

    def __init__(self, client, records=(), next_id=60):
        self.client = client
        self.records = dict((item["id"], copy.deepcopy(item)) for item in records)
        self.next_id = next_id
        page = {"total": 1, "hasMore": False}
        client.on_query("Views", dict(viewsPaginated=dict(page, items=[VIEW])))
        client.on_query("Zones", dict(zonesPaginated=dict(page, items=[ZONE])))
        client.on_query("ZoneByID", {"zoneById": ZONE})
        client.on_query("RecordById", lambda v: {"recordById": copy.deepcopy(self.records.get(v["id"]))})
        client.on_query("RecordByKey", self.by_key)
        client.on_query("TagValues", {"tagValues": []})
        client.on_query("TagDefinitionsForType", TAG_DEFINITIONS)
        client.on_write("POST", "/records/", self.create)
        client.on_write("PUT", "/tags/values", {"values": []})
        for record_id in list(self.records) + [next_id]:
            client.on_write("PUT", "/records/%d" % record_id, self.updater(record_id))
            client.on_write("DELETE", "/records/%d" % record_id, self.deleter(record_id))

    def by_key(self, variables):
        filters = variables["pagination"]["filters"]
        name = next(f for f in filters if f["field"] == "name")
        active = next(f["value"] for f in filters if f["field"] == "isActive")
        items = [item for item in self.records.values()
                 if item["type"] == variables["recordType"] and item["isActive"] == active
                 and (item["name"] is None if name["operator"] == "IS_NULL" else item["name"] == name["value"])]
        return {"recordsPaginated": {"items": copy.deepcopy(items)}}

    def create(self, body):
        values = body["data"] if isinstance(body["data"], list) else [body["data"]]
        flags = body.get("enabled_flags") or [True] * len(values)
        item = record(self.next_id, body["name"], body["type"], values, ttl=body.get("ttl"))
        item["values"] = [{"value": v, "enabled": f, "index": i} for i, (v, f) in enumerate(zip(values, flags))]
        self.records[self.next_id] = item
        return {"record_id": self.next_id, "zone_id": 10, "correlation_id": "corr-create"}

    def updater(self, record_id):
        def update(body):
            item = self.records[record_id]
            if "is_active" in body:
                item["isActive"] = body["is_active"]
            for key, field in (("name", "name"), ("ttl", "ttl"), ("record_set_ordering", "recordSetOrdering")):
                if key in body:
                    item[field] = body[key]
            if "data" in body:
                values = body["data"] if isinstance(body["data"], list) else [body["data"]]
                flags = body.get("enabled_flags") or [True] * len(values)
                item["data"] = values
                item["values"] = [{"value": v, "enabled": f, "index": i} for i, (v, f) in enumerate(zip(values, flags))]
            return {"record_id": record_id, "correlation_id": "corr-update"}
        return update

    def deleter(self, record_id):
        def delete(body):
            self.records.pop(record_id, None)
            return {"record_id": record_id, "correlation_id": "corr-delete"}
        return delete


A_ARGS = {"view": "internal", "zone": "corp.example.com", "name": "www", "type": "A", "ttl": 300,
          "values": ["192.0.2.10", "192.0.2.11"]}


def test_create_then_second_run_is_a_no_op(run_module, fake_client):
    backend = Backend(fake_client)
    result = run_module(dns_record, A_ARGS)
    assert result["changed"] is True
    assert result["id"] == 60
    assert fake_client.writes_made("POST") == [("write", "POST", "/records/", {
        "zone_id": 10, "name": "www", "type": "A", "data": ["192.0.2.10", "192.0.2.11"], "ttl": 300})]
    assert ("await_write", "corr-create") in fake_client.calls
    assert result["record"]["fqdn"] == "www.corp.example.com"
    assert result["record"]["rdata"] == ["192.0.2.10", "192.0.2.11"]

    fake_client.calls[:] = []
    again = run_module(dns_record, A_ARGS)
    assert again["changed"] is False
    assert fake_client.writes_made() == []
    assert backend.records[60]["ttl"] == 300


def test_update_sends_only_changed_fields(run_module, fake_client):
    Backend(fake_client, [record()])
    result = run_module(dns_record, dict(A_ARGS, ttl=600))
    assert result["changed"] is True
    assert fake_client.writes_made() == [("write", "PUT", "/records/55", {"ttl": 600})]


def test_values_change_sends_data_and_flags(run_module, fake_client):
    Backend(fake_client, [record()])
    run_module(dns_record, dict(A_ARGS, values=["192.0.2.10", "192.0.2.12"], disabled_values=["192.0.2.12"]))
    assert fake_client.writes_made() == [("write", "PUT", "/records/55", {
        "data": ["192.0.2.10", "192.0.2.12"], "enabled_flags": [True, False]})]


def test_check_mode_reports_create_without_writing(run_module, fake_client):
    Backend(fake_client)
    result = run_module(dns_record, A_ARGS, check_mode=True, diff=True)
    assert result["changed"] is True
    assert fake_client.writes_made() == []
    assert result["diff"]["before"] == {}
    assert result["diff"]["after"]["rdata"] == ["192.0.2.10", "192.0.2.11"]


def test_check_mode_reports_update_without_writing(run_module, fake_client):
    Backend(fake_client, [record()])
    result = run_module(dns_record, dict(A_ARGS, ttl=900), check_mode=True)
    assert result["changed"] is True
    assert fake_client.writes_made() == []


def test_diff_shows_before_and_after(run_module, fake_client):
    Backend(fake_client, [record()])
    result = run_module(dns_record, dict(A_ARGS, ttl=600), diff=True)
    assert result["diff"]["before"]["ttl"] == 300
    assert result["diff"]["after"]["ttl"] == 600


def test_delete_and_already_absent(run_module, fake_client):
    backend = Backend(fake_client, [record()])
    args = {"view": "internal", "zone": "corp.example.com", "name": "www", "type": "A", "state": "absent"}
    result = run_module(dns_record, args)
    assert result["changed"] is True
    assert fake_client.writes_made() == [("write", "DELETE", "/records/55", None)]
    assert 55 not in backend.records

    fake_client.calls[:] = []
    again = run_module(dns_record, args)
    assert again["changed"] is False
    assert fake_client.writes_made() == []


def test_absent_with_values_removes_only_those_values(run_module, fake_client):
    Backend(fake_client, [record()])
    args = dict(A_ARGS, state="absent", values=["192.0.2.11"])
    result = run_module(dns_record, args)
    assert result["changed"] is True
    assert fake_client.writes_made() == [("write", "PUT", "/records/55", {
        "data": "192.0.2.10", "enabled_flags": [True]})]
    assert run_module(dns_record, args)["changed"] is False


def test_approval_fail_mode_reports_request_id(run_module, fake_client):
    Backend(fake_client)

    def needs_approval(body):
        raise ApprovalRequiredError(321, "Record creation submitted for approval (request ID: 321)")

    fake_client.on_write("POST", "/records/", needs_approval)
    result = run_module(dns_record, A_ARGS, expect_fail=True)
    assert "request 321" in result["msg"]
    assert not [call for call in fake_client.calls if call[0] == "await_approval"]


def test_approval_wait_mode_waits_then_reads_the_record(run_module, fake_client):
    backend = Backend(fake_client)

    def approved_later(body):
        backend.create(body)
        raise ApprovalRequiredError(321, "submitted for approval")

    fake_client.on_write("POST", "/records/", approved_later)
    result = run_module(dns_record, dict(A_ARGS, approval_mode="wait"))
    assert ("await_approval", 321) in fake_client.calls
    assert result["changed"] is True
    assert result["id"] == 60
    assert not [call for call in fake_client.calls if call[0] == "await_write"]


def test_tags_are_applied_after_the_write(run_module, fake_client):
    Backend(fake_client, [record()])
    result = run_module(dns_record, dict(A_ARGS, tags={"Environment": "prod"}))
    assert result["changed"] is True
    assert fake_client.writes_made() == [("write", "PUT", "/tags/values", {
        "object_type": "DNS_RECORD", "object_id": 55, "level": "SPACE", "definition_id": 7, "values": ["prod"]})]


def test_unconfirmed_write_reports_changed_with_the_ids(run_module, fake_client):
    Backend(fake_client)

    def refuse_filter(result, tolerate_no_tasks=False):
        raise GraphQLError([{"message": "Jobs cannot be filtered by correlationId."}])
    fake_client.await_write = refuse_filter
    result = run_module(dns_record, A_ARGS, expect_fail=True)
    assert result["changed"] is True
    assert result["accepted_writes"] == [{"method": "POST", "path": "/records/", "status": 200,
                                          "ids": {"record_id": 60, "zone_id": 10}, "correlation_id": "corr-create"}]
    assert "accepted 1 change(s)" in result["msg"]


def test_failure_before_any_write_reports_unchanged(run_module, fake_client):
    Backend(fake_client, [record()])
    result = run_module(dns_record, dict(A_ARGS, tags={"Environment": " "}), expect_fail=True)
    assert result.get("changed", False) is False
    assert "accepted_writes" not in result
    assert result["error_type"] == "InvalidTagValueError"
    assert fake_client.writes_made() == []


def test_invalid_tag_value_fails_in_check_mode_without_writes(run_module, fake_client):
    Backend(fake_client)
    result = run_module(dns_record, dict(A_ARGS, tags={"Environment": " "}), check_mode=True, expect_fail=True)
    assert "cannot be empty" in result["msg"]
    assert fake_client.writes_made() == []


def test_matching_tags_are_not_rewritten(run_module, fake_client):
    Backend(fake_client, [record()])
    fake_client.on_query("TagValues", {"tagValues": [
        {"definitionId": 7, "level": "SPACE", "name": "Environment", "multiValue": False, "values": ["prod"],
         "origin": "OWN"}]})
    result = run_module(dns_record, dict(A_ARGS, tags={"Environment": "prod"}))
    assert result["changed"] is False
    assert fake_client.writes_made() == []


@pytest.mark.parametrize("args, message", [
    ({"type": "BOGUS"}, "type must be one of"),
    ({"type": "MX"}, 'MX records are configured with mx or data, not "values".'),
    ({"type": "CNAME"}, "CNAME records take exactly one value."),
    ({"disabled_values": ["192.0.2.10", "192.0.2.11"]}, "At least one value must stay enabled."),
    ({"disabled_values": ["192.0.2.99"]}, "disabled_values must be listed in values"),
    ({"values": None, "mx": [{"preference": 10, "exchange": "mx"}]}, 'A records are configured with values, not "mx".'),
])
def test_record_type_and_form_validation(run_module, fake_client, args, message):
    Backend(fake_client)
    result = run_module(dns_record, dict(A_ARGS, **args), expect_fail=True)
    assert message in result["msg"]
    assert fake_client.writes_made() == []


@pytest.mark.parametrize("name", ["WWW", " www ", "www.corp.example.com.", "WWW.Corp.Example.COM."])
def test_name_normalisation_finds_the_existing_record(run_module, fake_client, name):
    Backend(fake_client, [record()])
    result = run_module(dns_record, dict(A_ARGS, name=name, zone="Corp.Example.com."))
    assert result["changed"] is False
    assert fake_client.writes_made() == []


def test_apex_falls_back_to_records_without_a_name(run_module, fake_client):
    Backend(fake_client, [record(name=None, rtype="MX", values=[{"preference": 10, "exchange": "mx1.corp.example.com."}])])
    args = {"view": "internal", "zone": "corp.example.com", "name": "@", "type": "mx",
            "mx": [{"preference": 10, "exchange": "MX1.corp.example.com"}]}
    result = run_module(dns_record, args)
    assert result["changed"] is False
    assert result["record"]["mx"] == [{"preference": 10, "exchange": "mx1.corp.example.com."}]


def test_inactive_record_is_reactivated_instead_of_created(run_module, fake_client, monkeypatch):
    warnings = []
    monkeypatch.setattr(basic.AnsibleModule, "warn", lambda self, message: warnings.append(message))
    backend = Backend(fake_client, [record(56, active=False, values=["192.0.2.9"])])

    def refused(body):
        raise APIError(400, "POST", "/records/", "An inactive A record named www already exists in this zone")

    fake_client.on_write("POST", "/records/", refused)
    result = run_module(dns_record, A_ARGS)
    assert result["changed"] is True
    assert result["id"] == 56
    assert fake_client.writes_made("PUT") == [
        ("write", "PUT", "/records/56", {"is_active": True}),
        ("write", "PUT", "/records/56", {"name": "www", "type": "A", "data": ["192.0.2.10", "192.0.2.11"],
                                         "ttl": 300, "enabled_flags": [True, True]}),
    ]
    assert backend.records[56]["isActive"] is True
    assert any("Reactivated" in warning for warning in warnings)


def test_record_retired_by_zone_sync_after_create_is_reactivated(run_module, fake_client):
    backend = Backend(fake_client)
    plain_create = backend.create

    def create_then_retire(body):
        answer = plain_create(body)
        backend.records[answer["record_id"]]["isActive"] = False
        return answer

    fake_client.on_write("POST", "/records/", create_then_retire)
    result = run_module(dns_record, A_ARGS)
    assert ("write", "PUT", "/records/60", {"is_active": True}) in fake_client.writes_made()
    assert result["record"]["active"] is True


def test_active_duplicate_is_refused(run_module, fake_client):
    Backend(fake_client)

    def duplicate(body):
        raise APIError(400, "POST", "/records/", "Record with this name and type already exists in the zone")

    fake_client.on_write("POST", "/records/", duplicate)
    result = run_module(dns_record, A_ARGS, expect_fail=True)
    assert "already exists" in result["msg"]


def test_rename_by_id(run_module, fake_client):
    Backend(fake_client, [record()])
    result = run_module(dns_record, {"id": 55, "name": "web"})
    assert fake_client.writes_made() == [("write", "PUT", "/records/55", {"name": "web"})]
    assert result["record"]["name"] == "web"


def test_type_cannot_change_by_id(run_module, fake_client):
    Backend(fake_client, [record()])
    result = run_module(dns_record, {"id": 55, "type": "AAAA", "values": ["2001:db8::1"]}, expect_fail=True)
    assert "type cannot be changed" in result["msg"]


def test_structured_data_compares_ignoring_key_order_and_number_format(run_module, fake_client):
    data = {"algorithm": 1, "fp_type": 2, "fingerprint": "abcd"}
    Backend(fake_client, [record(rtype="SSHFP", values=[data])])
    args = {"zone_id": 10, "name": "www", "type": "SSHFP", "data": '{"fingerprint": "abcd", "fp_type": 2.0, "algorithm": 1}'}
    assert run_module(dns_record, args)["changed"] is False
    assert fake_client.writes_made() == []
