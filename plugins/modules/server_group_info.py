#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

DOCUMENTATION = r"""
module: server_group_info
short_description: List OmniDDI server groups
version_added: 3.3.0
description:
  - Returns DNS, DHCP and analytics server groups, optionally narrowed by id, name or type.
  - When O(id) or O(name) is set, each group also lists its servers and its own tags.
options:
  id:
    description: Return only the server group with this id.
    type: int
  name:
    description: Return only server groups with exactly this name.
    type: str
  type:
    description: Return only server groups of this type.
    type: str
    choices: [dns, dhcp, analytics]
extends_documentation_fragment:
  - akamai_ddi.omniddi.connection
attributes:
  check_mode:
    description: Can run in check mode and return the same result.
    support: full
  diff_mode:
    description: Returns no diff; the module changes nothing.
    support: none
author:
  - Akamai-DDI OmniDDI Team (@Akamai-DDI)
"""

EXAMPLES = r"""
- name: Find the DHCP group for a dhcp_subnet
  akamai_ddi.omniddi.server_group_info:
    name: dhcp-emea
    type: dhcp
  register: group

- name: Use its id
  ansible.builtin.debug:
    msg: "{{ group.server_groups[0].id }}"
"""

RETURN = r"""
server_groups:
  description: The matching server groups, sorted by id.
  returned: always
  type: list
  elements: dict
  contains:
    id:
      description: Server group id.
      type: int
    name:
      description: Server group name.
      type: str
    type:
      description: C(dns), C(dhcp) or C(analytics).
      type: str
    description:
      description: Description.
      type: str
    dns_vendor_id:
      description: DNS vendor id.
      type: int
    dhcp_vendor_id:
      description: DHCP vendor id.
      type: int
    scope_id:
      description: Protocol scope id, as a string.
      type: str
    protocol:
      description: C(IPv4), C(IPv6) or C(Both).
      type: str
    servers:
      description: Member servers with their roles, sorted by server id. Only with O(id) or O(name).
      type: list
      elements: dict
      returned: when id or name is set
    tags:
      description: Own single-value tags. Only with O(id) or O(name).
      type: dict
      returned: when id or name is set
    tags_list:
      description: Own multi-value tags. Only with O(id) or O(name).
      type: dict
      returned: when id or name is set
"""

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.client import eq_filter
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.common import OmniDDIModule
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.tags import read_tags

GROUP_FIELDS = "id name description type dnsVendorId dhcpVendorId protocol protocolId"
BY_ID_QUERY = ("query ServerGroupByID($id: Int!) { serverGroupById(id: $id) { %s serversList { id sg_role } } }"
               % GROUP_FIELDS)
LIST_QUERY = """query ServerGroups($pagination: PaginationInput, $type: String) {
  serverGroupsPaginated(pagination: $pagination, type: $type) {
    items { %s }
    total
    hasMore
  }
}""" % GROUP_FIELDS
TAG_TYPES = {"dns": "DNS_SERVER_GROUP", "dhcp": "DHCP_SERVER_GROUP"}


def scope_id(value):
    try:
        return str(int(value))
    except (TypeError, ValueError):
        return None


def to_result(group):
    return {
        "id": group.get("id"),
        "name": group.get("name"),
        "type": group.get("type"),
        "description": group.get("description"),
        "dns_vendor_id": group.get("dnsVendorId"),
        "dhcp_vendor_id": group.get("dhcpVendorId"),
        "scope_id": scope_id(group.get("protocolId")),
        "protocol": group.get("protocol"),
    }


def with_details(client, group):
    full = client.query(BY_ID_QUERY, {"id": group["id"]}).get("serverGroupById") or group
    result = to_result(full)
    servers = [{"server_id": item.get("id"), "role": str(item.get("sg_role") or "").lower() or None}
               for item in full.get("serversList") or []]
    result["servers"] = sorted(servers, key=lambda item: item["server_id"] or 0)
    object_type = TAG_TYPES.get(str(full.get("type") or "").lower())
    result["tags"], result["tags_list"] = read_tags(client, object_type, full["id"]) if object_type else ({}, {})
    return result


def list_groups(client, group_id=None, name=None, group_type=None):
    if group_id is not None:
        found = client.query(BY_ID_QUERY, {"id": group_id}).get("serverGroupById")
        groups = [found] if found else []
    else:
        variables = {"pagination": {"filters": [eq_filter("name", name)]} if name else {}}
        if group_type:
            variables["type"] = group_type
        groups = client.paginate(LIST_QUERY, "serverGroupsPaginated", variables, sort_by="id")
    groups = [group for group in groups if (name is None or group.get("name") == name) and (
        group_type is None or str(group.get("type") or "").lower() == group_type)]
    if group_id is not None or name is not None:
        results = [with_details(client, group) for group in groups]
    else:
        results = [to_result(group) for group in groups]
    return sorted(results, key=lambda item: item["id"] or 0)


def main():
    module = OmniDDIModule(
        argument_spec=dict(
            id=dict(type="int"),
            name=dict(type="str"),
            type=dict(type="str", choices=["dns", "dhcp", "analytics"]),
        ),
    )
    params = module.params
    groups = module.run(lambda: list_groups(module.client, params["id"], params["name"], params["type"]))
    module.exit(changed=False, server_groups=groups)


if __name__ == "__main__":
    main()
