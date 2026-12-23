# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

import ipaddress

import pytest

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils import ipam
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import APIError, ConfigError, OmniDDIError
from ansible_collections.akamai_ddi.omniddi.tests.unit.plugins.modules.harness import FakeClient
from ansible_collections.akamai_ddi.omniddi.tests.unit.plugins.modules.ipam_fakes import Tree, node


def free_blocks(container, prefix_length, taken=()):
    """Answers next-free-subnet like OmniDDI: the lowest aligned block overlapping neither taken nor exclude."""
    network = ipaddress.ip_network(container)

    def answer(query):
        excluded = [ipaddress.ip_network(item) for item in list(taken) + list(query.get("exclude") or [])]
        for block in network.subnets(new_prefix=prefix_length):
            if not any(block.overlaps(item) for item in excluded):
                return {"container": {"id": 10, "cidr": container}, "cidr": str(block)}
        raise APIError(409, "GET", "/ipam/next-free-subnet", "full", "NO_FREE_SUBNET", structured=True)
    return answer


@pytest.fixture
def client():
    return FakeClient()


def test_next_free_ips_returns_distinct_addresses_by_cidr(client):
    client.on_get("/ipam/next-free-ip", lambda q: {"addresses": ["10.0.0.%d" % (5 + i) for i in range(q["count"])]})
    found = ipam.next_free_ips(client, "10.0.0.0/24", count=3, exclude=[" 10.0.0.4 "])
    assert found == ["10.0.0.5", "10.0.0.6", "10.0.0.7"]
    assert client.calls[0][2] == {"subnet_cidr": "10.0.0.0/24", "count": 3, "exclude": ["10.0.0.4"]}


def test_next_free_ips_by_id_and_ipv6_canonical(client):
    client.on_get("/ipam/next-free-ip", {"addresses": ["2001:DB8:0::A"]})
    assert ipam.next_free_ips(client, "42") == ["2001:db8::a"]
    assert client.calls[0][2] == {"subnet_id": 42, "count": 1}


def test_next_free_ips_canonicalises_ipv6_cidr(client):
    client.on_get("/ipam/next-free-ip", {"addresses": ["2001:db8::1"]})
    ipam.next_free_ips(client, "2001:DB8:0:0::/64")
    assert client.calls[0][2]["subnet_cidr"] == "2001:db8::/64"


def test_next_free_ips_empty_when_exhausted(client):
    client.on_get("/ipam/next-free-ip", APIError(409, "GET", "/ipam/next-free-ip", "x", "INSUFFICIENT_FREE_IPS",
                                                 structured=True))
    assert ipam.next_free_ips(client, 7, count=5) == []


def test_next_free_ips_refuses_duplicates(client):
    client.on_get("/ipam/next-free-ip", {"addresses": ["10.0.0.5", "10.0.0.5"]})
    with pytest.raises(OmniDDIError):
        ipam.next_free_ips(client, 7, count=2)


@pytest.mark.parametrize("count", [0, 101])
def test_next_free_ips_validates_count(client, count):
    with pytest.raises(ConfigError):
        ipam.next_free_ips(client, 7, count=count)


def test_next_free_ips_refuses_host_bits(client):
    with pytest.raises(ConfigError):
        ipam.next_free_ips(client, "10.0.0.1/24")


def test_next_free_subnets_are_unique_and_excluded_progressively(client):
    client.on_get("/ipam/next-free-subnet", free_blocks("10.20.0.0/16", 24, taken=["10.20.0.0/24"]))
    found = ipam.next_free_subnets(client, 10, 24, count=3)
    assert found == ["10.20.1.0/24", "10.20.2.0/24", "10.20.3.0/24"]
    assert len(set(found)) == 3
    assert [call[2].get("exclude") for call in client.calls] == [
        None, ["10.20.1.0/24"], ["10.20.1.0/24", "10.20.2.0/24"]]


def test_next_free_subnets_ipv6_by_cidr(client):
    client.on_get("/ipam/next-free-subnet", free_blocks("2001:db8::/48", 64))
    assert ipam.next_free_subnets(client, "2001:DB8::/48", 64, count=2) == ["2001:db8::/64", "2001:db8:0:1::/64"]
    assert client.calls[0][2]["container_cidr"] == "2001:db8::/48"


def test_next_free_subnets_all_or_nothing(client):
    client.on_get("/ipam/next-free-subnet", free_blocks("10.20.0.0/23", 24))
    assert ipam.next_free_subnets(client, 10, 24, count=3) == []


def test_next_free_subnets_detects_repeated_block(client):
    client.on_get("/ipam/next-free-subnet", {"cidr": "10.20.1.0/24"})
    with pytest.raises(OmniDDIError):
        ipam.next_free_subnets(client, 10, 24, count=2)


def test_next_free_subnets_exclude_budget(client):
    with pytest.raises(ConfigError):
        ipam.next_free_subnets(client, 10, 24, count=2, exclude=["10.%d.0.0/16" % i for i in range(100)])


def test_resolve_cidr_walks_down_matching_family(client):
    Tree(client, node(10, "CONTAINER", 1, "10.0.0.0/8"), node(11, "CONTAINER", 10, "10.20.0.0/16"),
         node(12, "SUBNET", 11, "10.20.1.0/24"), node(13, "CONTAINER", 2, "2001:db8::/32"))
    assert ipam.resolve_cidr(client, "10.20.1.0/24")["id"] == 12
    assert ipam.resolve_cidr(client, "10.20.1.0/24", "CONTAINER") is None
    assert ipam.resolve_cidr(client, "2001:DB8::/32")["id"] == 13
    assert ipam.resolve_cidr(client, "10.30.0.0/16") is None


def test_fetch_of_wrong_type_is_an_error(client):
    Tree(client, node(12, "SUBNET", 1, "10.20.1.0/24"))
    with pytest.raises(OmniDDIError, match="is a SUBNET, not a CONTAINER"):
        ipam.fetch_node_of_type(client, 12, "CONTAINER")


def test_find_family_and_deepest_container(client):
    Tree(client, node(10, "CONTAINER", 1, "10.0.0.0/8"), node(11, "CONTAINER", 10, "10.20.0.0/16"))
    assert ipam.find_family(client, "ipv6")["id"] == 2
    assert ipam.deepest_container_below(client, 1, ipaddress.ip_network("10.20.5.0/24"))["id"] == 11
    assert ipam.deepest_container_below(client, 11, ipaddress.ip_network("10.20.5.0/24")) is None


def test_walk_containers_filters_by_tags_and_search(client):
    Tree(client, node(10, "CONTAINER", 1, "10.0.0.0/8", "core", tags={"Environment": "prod"}),
         node(11, "CONTAINER", 10, "10.20.0.0/16", "edge", tags={"Apps": ["web", "db"], "Environment": "prod"}),
         node(12, "CONTAINER", 1, "172.16.0.0/12", "lab", tags={"Environment": "dev"}))
    found = ipam.walk_containers(client, tags={"Environment": "prod"})
    assert [item["id"] for item in found] == [10, 11]
    assert [item["id"] for item in ipam.walk_containers(client, tags={"Apps": "db"})] == [11]
    assert [item["id"] for item in ipam.walk_containers(client, recursive=False)] == [10, 12]
    assert [item["id"] for item in ipam.walk_containers(client, search="EDGE")] == [11]


def test_tag_filters_are_sorted_tag_fields():
    assert ipam.tag_filters_from({"b": 1, "a": "x"}) == [
        {"field": "tag.a", "operator": "EQ", "value": "x"}, {"field": "tag.b", "operator": "EQ", "value": "1"}]


def test_check_network_address():
    assert str(ipam.check_network_address(" 2001:DB8::/32 ")) == "2001:db8::/32"
    with pytest.raises(ConfigError, match="host bits"):
        ipam.check_network_address("10.0.0.1/24")
    with pytest.raises(ConfigError):
        ipam.check_network_address("10.0.0.0/33")


def test_split_tags_skips_inherited_marker():
    assert ipam.split_tags({"@inherited": ["a"], "A": 1, "B": ["x", 2], "C": None}) == (
        {"A": "1"}, {"B": ["x", "2"]})
