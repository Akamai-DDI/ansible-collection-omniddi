# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

from ansible_collections.akamai_ddi.omniddi.plugins.modules import dhcp_host_reservation_info
from ansible_collections.akamai_ddi.omniddi.tests.unit.plugins.modules.ipam_fakes import Tree, node

ROWS = [{"id": 1, "name": "printer", "subnet_id": 30, "server_group_id": 5, "identifier_type": "MAC_ADDRESS",
         "identifier": "00:1a:2b:3c:4d:5e", "ip_address": "10.20.1.20", "is_dhcp6": False,
         "subnet": "10.20.1.0/24", "description": None, "tags": {"Environment": "prod"}}]


def test_filters_by_subnet_cidr_and_tags(run_module, fake_client):
    Tree(fake_client, node(30, "SUBNET", 1, "10.20.1.0/24"))
    fake_client.on_query("HostReservations", {"hostReservationsPaginated": {"items": ROWS, "total": 1,
                                                                            "hasMore": False}})
    result = run_module(dhcp_host_reservation_info, {"subnet_cidr": "10.20.1.0/24", "tags": {"Environment": "prod"},
                                                     "name": "printer"})
    sent = [call for call in fake_client.calls if call[1] == "HostReservations"][0][2]
    assert sent == {"subnetId": 30, "pagination": {"filters": [
        {"field": "name", "operator": "EQ", "value": "printer"},
        {"field": "tag.Environment", "operator": "EQ", "value": "prod"}]}}
    assert result["reservations"][0]["mac_address"] == "00:1a:2b:3c:4d:5e"
    assert result["reservations"][0]["tags"] == {"Environment": "prod"}
