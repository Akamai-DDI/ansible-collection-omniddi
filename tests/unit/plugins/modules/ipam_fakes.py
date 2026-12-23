# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0
"""Stateful fake IP space tree, tag store and DHCP tables wired onto the harness FakeClient."""

from __future__ import annotations

import copy
import ipaddress

from ansible.module_utils.common import warnings as ansible_warnings

FAMILY4 = {"id": 1, "type": "FAMILY", "parentId": None, "label": "IPv4", "cidr": None, "protocol": "IPv4",
           "hasChildren": True}
FAMILY6 = {"id": 2, "type": "FAMILY", "parentId": None, "label": "IPv6", "cidr": None, "protocol": "IPv6",
           "hasChildren": True}
DEFINITIONS = [
    {"id": 7, "level": "SPACE", "name": "Environment", "dataType": "STRING", "multiValue": False},
    {"id": 8, "level": "SPACE", "name": "Owner", "dataType": "STRING", "multiValue": False},
    {"id": 9, "level": "SPACE", "name": "Apps", "dataType": "LIST", "multiValue": True,
     "allowedValues": ["web", "db", "print", "x"]},
]


def node(node_id, node_type, parent_id, cidr, label=None, **extra):
    network = ipaddress.ip_network(cidr, strict=False)
    item = {"id": node_id, "type": node_type, "parentId": parent_id, "label": label or cidr, "cidr": cidr,
            "prefixLength": network.prefixlen, "protocol": "IPv4" if network.version == 4 else "IPv6",
            "hasChildren": False, "description": None, "vlan": None, "owner": None, "businessUnitId": 1,
            "status": "ACTIVE", "createdOn": "2026-01-01T00:00:00", "updatedOn": "2026-01-01T00:00:00",
            "tags": {}, "subnetId": None}
    item.update(extra)
    return item


class Tree:
    def __init__(self, client, *nodes):
        self.client = client
        self.nodes = {}
        self.tags = {}
        self.dhcp = {}
        for item in (FAMILY4, FAMILY6) + nodes:
            self.add(item)
        client.on_query("IpamNodeById", lambda v: {"ipSpaceNodeById": copy.deepcopy(self.nodes.get(v["id"]))})
        client.on_query("IpamNodeChildren", lambda v: {"ipSpaceChildren": self.children(v.get("parentId"))})
        client.on_query("IpamNodeAncestors", lambda v: {"ipSpaceAncestors": self.ancestors(v["nodeId"])})
        client.on_query("IpamSubnets", self.subnets)
        client.on_query("IpamDhcpConfig", lambda v: {"subnetById": {"id": v["id"]} if v["id"] in self.dhcp else None})
        client.on_query("TagValues", self.tag_values)
        client.on_query("TagDefinitionsForType", lambda v: {"tagDefinitionsForType": DEFINITIONS})
        client.on_write("PUT", "/tags/values", self.put_tag)

    def add(self, item):
        self.nodes[item["id"]] = copy.deepcopy(item)
        parent = self.nodes.get(item.get("parentId"))
        if parent is not None:
            parent["hasChildren"] = True

    def children(self, parent_id):
        return [copy.deepcopy(item) for item in self.nodes.values() if item.get("parentId") == parent_id]

    def ancestors(self, node_id):
        found, current = [], self.nodes.get(node_id)
        while current and current.get("parentId") is not None:
            found.append({"id": current["parentId"]})
            current = self.nodes.get(current["parentId"])
        return found

    def subnets(self, variables):
        pagination = variables.get("pagination") or {}
        search = (pagination.get("search") or "").lower()
        items = [copy.deepcopy(item) for item in self.nodes.values() if item["type"] == "SUBNET"
                 and (not search or search in (item["label"] or "").lower() or search in item["cidr"].lower())]
        return {"managedSubnetsPaginated": {"items": items, "total": len(items), "hasMore": False}}

    def tag_values(self, variables):
        rows = []
        for name, values in self.tags.get((variables["objectType"], variables["objectId"]), {}).items():
            definition = next(item for item in DEFINITIONS if item["name"] == name)
            rows.append({"definitionId": definition["id"], "level": "SPACE", "name": name,
                         "multiValue": definition["multiValue"], "values": values, "origin": "OWN"})
        return {"tagValues": rows}

    def put_tag(self, body):
        held = self.tags.setdefault((body["object_type"], body["object_id"]), {})
        name = self.definition_name(body["definition_id"])
        if body["values"]:
            held[name] = body["values"]
        else:
            held.pop(name, None)
        return {"values": body["values"]}

    @staticmethod
    def definition_name(definition_id):
        return next(item["name"] for item in DEFINITIONS if item["id"] == definition_id)


def writes(client, method=None, path=None):
    return [call for call in client.writes_made(method) if path is None or call[2] == path]


def tag_writes(client):
    return writes(client, "PUT", "/tags/values")


def warnings_seen():
    return [str(item) for item in ansible_warnings.get_warning_messages()]
