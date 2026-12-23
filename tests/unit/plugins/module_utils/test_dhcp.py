# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

import pytest

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils import dhcp
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import OmniDDIError
from ansible_collections.akamai_ddi.omniddi.tests.unit.plugins.modules.harness import FakeClient
from ansible_collections.akamai_ddi.omniddi.tests.unit.plugins.modules.ipam_fakes import Tree, node

ROWS = [
    {"id": 1, "name": "printer", "subnet_id": 30, "server_group_id": 5, "identifier_type": "MAC_ADDRESS",
     "identifier": "00-1A-2B-3C-4D-5E", "ip_address": "10.20.1.20", "is_dhcp6": False, "subnet": "10.20.1.0/24",
     "description": None, "tags": {"Environment": "prod", "Apps": ["print"]}},
    {"id": 2, "name": "phone", "subnet_id": 30, "server_group_id": 5, "identifier_type": "DUID",
     "identifier": "00:01", "ip_address": "10.20.1.21", "is_dhcp6": False, "subnet": "10.20.1.0/24",
     "description": "", "tags": None},
]


@pytest.fixture
def client():
    fake = FakeClient()
    fake.on_query("HostReservations", {"hostReservationsPaginated": {"items": ROWS, "total": 2, "hasMore": False}})
    return fake


def test_list_host_reservations_by_cidr_with_tag_filters(client):
    Tree(client, node(30, "SUBNET", 1, "10.20.1.0/24"))
    filters = [{"field": "tag.Environment", "operator": "EQ", "value": "prod"}]
    found = dhcp.list_host_reservations(client, "10.20.1.0/24", filters)
    sent = [call for call in client.calls if call[1] == "HostReservations"][0][2]
    assert sent == {"pagination": {"filters": filters}, "subnetId": 30}
    assert found[0]["mac_address"] == "00:1a:2b:3c:4d:5e"
    assert found[0]["identifier_type"] == "Mac Address"
    assert found[0]["tags"] == {"Environment": "prod"}
    assert found[0]["tags_list"] == {"Apps": ["print"]}
    assert found[1]["mac_address"] is None
    assert found[1]["tags"] == {}


def test_list_host_reservations_unknown_subnet_is_empty(client):
    Tree(client)
    assert dhcp.list_host_reservations(client, "10.99.0.0/24") == []


def test_list_host_reservations_all_and_by_id(client):
    assert [row["id"] for row in dhcp.list_host_reservations(client)] == [1, 2]
    dhcp.list_host_reservations(client, 30)
    assert client.calls[-1][2] == {"pagination": {}, "subnetId": 30}


def test_options_compare_by_order_code_data_and_shared_descriptors():
    remote = [{"code": 6, "data": "10.0.0.53", "name": "domain-name-servers", "csv-format": True}]
    assert dhcp.options_equal([{"code": 6, "data": " 10.0.0.53 "}], remote)
    assert dhcp.options_equal([{"code": 6, "data": "10.0.0.53", "name": "DOMAIN-NAME-SERVERS"}], remote)
    assert not dhcp.options_equal([{"code": 6, "data": "10.0.0.53", "csv_format": False}], remote)
    assert not dhcp.options_equal([{"code": 6, "data": "10.0.0.54"}], remote)
    assert not dhcp.options_equal([{"code": 3, "data": "x"}, {"code": 6, "data": "10.0.0.53"}],
                                  [remote[0], {"code": 3, "data": "x"}])
    assert dhcp.options_equal([{"code": 6, "data": "10.0.0.53", "space": "dhcp4"}], remote)


def test_options_to_wire_drops_unset_descriptors():
    assert dhcp.options_to_wire([{"code": 6, "data": "a", "name": None, "space": "dhcp4", "csv_format": False,
                                  "data_type": None}]) == [{"code": 6, "data": "a", "space": "dhcp4",
                                                            "csv_format": False}]


def test_settings_changes_only_lists_differences():
    dto = {"config": '{"lease_time": 8, "lease_time_unit": "hrs", "enable_ddns": false, '
                     '"ddns_config": {"tsig_key_id": 3, "server": "10.0.0.2"}}',
           "pools": '[{"pool": "10.0.0.10-10.0.0.20", "name": "a"}]', "optionData": [],
           "clientClasses": [{"id": 2}, {"id": 1}], "vlans": [{"id": 9}]}
    same = {"pools": [{"pool": "10.0.0.10 -10.0.0.20", "name": "a", "client_class_id": None, "option_data": None}],
            "option_data": [], "client_class_ids": [1, 2], "lease_time": 8, "lease_time_unit": "hrs",
            "enable_ddns": False, "ddns_config": {"tsig_key_id": 3}, "vlan_id": 9}
    assert dhcp.settings_changes(same, dto) == {}
    changed = dict(same, lease_time_unit="days", ddns_config={"tsig_key_id": 4}, client_class_ids=[1], vlan_id=10)
    assert dhcp.settings_changes(changed, dto) == {"lease_time": 8, "lease_time_unit": "days",
                                                   "ddns_config": {"tsig_key_id": 4}, "client_class_ids": [1],
                                                   "vlan_id": 10}
    assert dhcp.settings_changes({"pools": []}, dto) == {"pools": []}


def test_check_pool_range():
    dhcp.check_pool_range("2001:db8::10 - 2001:db8::20")
    for bad in ("10.0.0.20-10.0.0.10", "10.0.0.1", "10.0.0.1-2001:db8::1", "x-y"):
        with pytest.raises(OmniDDIError):
            dhcp.check_pool_range(bad)


def test_identifier_normalisation():
    assert dhcp.identifier_type_label("MAC_ADDRESS") == "Mac Address"
    assert dhcp.identifier_type_label("mac address") == "Mac Address"
    assert dhcp.identifier_type_label("") is None
    assert dhcp.canonical_identifier(" AA-BB-CC-DD-EE-FF ") == "aa:bb:cc:dd:ee:ff"


def test_count_dependents(client):
    client.on_query("DhcpSubnetReservationCount", {"hostReservationsPaginated": {"total": 3}})
    client.on_query("DhcpSubnetActiveLeaseCount", lambda v: {"leasesPaginated": {"total": len(
        v["pagination"]["filters"])}})
    assert dhcp.count_dependents(client, 30) == (3, 1)
