# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

import ipaddress

from ansible_collections.akamai_ddi.omniddi.plugins.modules import ipam_next_free_subnet_info


def answer(query):
    excluded = [ipaddress.ip_network(item) for item in query.get("exclude") or []]
    for block in ipaddress.ip_network("10.20.0.0/16").subnets(new_prefix=query["prefix_length"]):
        if not any(block.overlaps(item) for item in excluded):
            return {"cidr": str(block)}
    return {"cidr": None}


def test_returns_count_non_overlapping_blocks(run_module, fake_client):
    fake_client.on_get("/ipam/next-free-subnet", answer)
    result = run_module(ipam_next_free_subnet_info, {"container_cidr": "10.20.0.0/16", "prefix_length": 26,
                                                     "count": 3, "exclude": ["10.20.0.0/25"]})
    assert result["cidrs"] == ["10.20.0.128/26", "10.20.0.192/26", "10.20.1.0/26"]
    assert result["cidr"] == "10.20.0.128/26"
    assert result["network_addr"] == "10.20.0.128"
