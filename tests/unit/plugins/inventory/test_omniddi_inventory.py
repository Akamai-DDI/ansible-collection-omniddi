# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

import sys

import pytest

from ansible.inventory.data import InventoryData
from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import inventory_loader

RECORDS = [
    {"id": 1, "name": "web1", "fqdn": "web1.lab.example.test", "type": "A", "values": ["10.1.0.10", "10.1.0.11"],
     "enabled": True, "tags": {"Role": "web", "Environment": "dev"}},
    {"id": 2, "name": "db1", "fqdn": "db1.lab.example.test", "type": "A", "values": ["10.1.0.20"], "enabled": True,
     "tags": {"Role": "db", "Environment": "dev"}},
    {"id": 3, "name": "old", "fqdn": "old.lab.example.test", "type": "A", "values": ["10.1.0.30"], "enabled": False,
     "tags": {"Role": "web"}},
]
RESERVATIONS = [
    {"id": 7, "name": "printer", "ip_address": "10.2.0.5", "tags": {"Role": "web"}},
    {"id": 8, "name": "", "ip_address": "10.2.0.6", "tags": None},
]


@pytest.fixture
def inventory(monkeypatch, tmp_path):
    plugin = inventory_loader.get("akamai_ddi.omniddi.omniddi")
    module = sys.modules[type(plugin).__module__]
    calls = {}
    monkeypatch.setattr(module, "client_from_options", lambda get_option: object())

    def records(client, **kwargs):
        calls.setdefault("records", []).append(kwargs)
        return RECORDS

    def reservations(client, **kwargs):
        calls.setdefault("reservations", []).append(kwargs)
        return RESERVATIONS

    monkeypatch.setattr(module, "list_records", records)
    monkeypatch.setattr(module, "list_host_reservations", reservations)

    def parse(config):
        path = tmp_path / "lab.omniddi.yml"
        path.write_text(config)
        data = InventoryData()
        assert plugin.verify_file(str(path))
        plugin.parse(data, DataLoader(), str(path), cache=False)
        return data, calls

    return parse


CONNECTION = """
endpoint: https://omniddi.test
username: automation@example.test
password: test-only
"""


def test_tag_filter_is_sent_and_enforced_client_side(inventory):
    data, calls = inventory("plugin: akamai_ddi.omniddi.omniddi\ntags: {Role: web}\nzones: [lab.example.test]\n" + CONNECTION)
    assert sorted(data.hosts) == ["web1.lab.example.test"]
    host = data.hosts["web1.lab.example.test"]
    assert host.vars["ansible_host"] == "10.1.0.10"
    assert host.vars["omniddi_tags"]["Role"] == "web"
    sent = calls["records"][0]
    assert sent["zone"] == "lab.example.test"
    assert sent["tag_filters"] == [{"field": "tag.Role", "operator": "EQ", "value": "web"}]


def test_list_tag_values_become_in_filters_and_keyed_groups(inventory):
    config = ("plugin: akamai_ddi.omniddi.omniddi\ntags: {Role: [web, db]}\n"
              "keyed_groups: [{key: omniddi_tags.Role, prefix: role}]\n" + CONNECTION)
    data, calls = inventory(config)
    assert sorted(data.hosts) == ["db1.lab.example.test", "web1.lab.example.test"]
    assert calls["records"][0]["tag_filters"][0]["operator"] == "IN"
    assert "role_web" in data.groups and "role_db" in data.groups


def test_host_reservations_with_ip_hostnames(inventory):
    config = "plugin: akamai_ddi.omniddi.omniddi\nsources: [host_reservations]\nhostname: ip\n" + CONNECTION
    data, calls = inventory(config)
    assert sorted(data.hosts) == ["10.2.0.5", "10.2.0.6"]
    assert data.hosts["10.2.0.5"].vars["omniddi_source"] == "host_reservation"
    assert "records" not in calls


def test_other_files_are_not_claimed():
    plugin = inventory_loader.get("akamai_ddi.omniddi.omniddi")
    assert not plugin.verify_file("/tmp/hosts.yml")


def test_reservation_matches_on_a_multi_value_tag(inventory, monkeypatch):
    monkeypatch.setitem(globals(), "RESERVATIONS", [
        {"id": 9, "name": "dr-host", "ip_address": "10.2.0.7", "tags": {}, "tags_list": {"Environment": ["prod", "dr"]}},
    ])
    config = "plugin: akamai_ddi.omniddi.omniddi\nsources: [host_reservations]\ntags: {Environment: prod}\n" + CONNECTION
    data, _calls = inventory(config)
    assert sorted(data.hosts) == ["dr-host"]
    assert data.hosts["dr-host"].vars["omniddi_tags"] == {"Environment": ["prod", "dr"]}


def test_disabled_record_values_are_not_used_as_ansible_host(inventory, monkeypatch):
    monkeypatch.setitem(globals(), "RECORDS", [
        {"id": 4, "name": "api", "fqdn": "api.lab.example.test", "type": "A", "values": ["10.1.0.40", "10.1.0.41"],
         "disabled_values": ["10.1.0.40"], "enabled": True, "tags": {}},
    ])
    data, _calls = inventory("plugin: akamai_ddi.omniddi.omniddi\n" + CONNECTION)
    assert data.hosts["api.lab.example.test"].vars["ansible_host"] == "10.1.0.41"
