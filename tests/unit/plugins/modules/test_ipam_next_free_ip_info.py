# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import APIError
from ansible_collections.akamai_ddi.omniddi.plugins.modules import ipam_next_free_ip_info


def test_returns_count_distinct_addresses(run_module, fake_client):
    fake_client.on_get("/ipam/next-free-ip", lambda q: {"addresses": ["10.0.0.%d" % (10 + i) for i in range(
        q["count"])]})
    result = run_module(ipam_next_free_ip_info, {"subnet_cidr": "10.0.0.0/24", "count": 4})
    assert result["changed"] is False
    assert result["addresses"] == ["10.0.0.10", "10.0.0.11", "10.0.0.12", "10.0.0.13"]
    assert result["ip_address"] == "10.0.0.10"


def test_exhausted_subnet_returns_empty(run_module, fake_client):
    fake_client.on_get("/ipam/next-free-ip", APIError(409, "GET", "/ipam/next-free-ip", "full", "NO_FREE_IP",
                                                      structured=True))
    result = run_module(ipam_next_free_ip_info, {"subnet_id": 30})
    assert result["addresses"] == []
    assert result["ip_address"] is None


def test_count_out_of_range_fails(run_module, fake_client):
    result = run_module(ipam_next_free_ip_info, {"subnet_id": 30, "count": 101}, expect_fail=True)
    assert "count must be between 1 and 100" in result["msg"]
