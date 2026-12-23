#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

DOCUMENTATION = r"""
module: ipam_subnet_info
short_description: List OmniDDI IPAM subnets
version_added: 3.3.0
description:
  - Returns IPAM subnets, either one by O(id) or O(cidr), or every subnet matching the filters.
  - Tag and field filters run in OmniDDI, so large IP spaces are filtered without downloading every subnet.
options:
  id:
    description: Return only the subnet with this id.
    type: int
  cidr:
    description: Return only the subnet with this CIDR. Spellings of the same network are equal.
    type: str
  search:
    description: Return only subnets whose name, CIDR, owner or description contains this text.
    type: str
  scope_node_id:
    description: Return only subnets below this container or family node.
    type: int
  filters:
    description: Field filters, all of which must match.
    type: list
    elements: dict
    suboptions:
      field:
        description: Field to filter on, for example C(name), C(networkAddress), C(status), C(vlan) or C(owner).
        type: str
        required: true
      operator:
        description: Comparison.
        type: str
        required: true
        choices: [EQ, NEQ, CONTAINS, NOT_CONTAINS, STARTS_WITH, ENDS_WITH, IS_NULL, NOT_NULL]
      value:
        description: Value to compare with. Not needed for C(IS_NULL) and C(NOT_NULL).
        type: str
  tags:
    description: Return only subnets with these tag values, as a mapping of tag name to value.
    type: dict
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
- name: List production subnets in a container
  akamai_ddi.omniddi.ipam_subnet_info:
    scope_node_id: 42
    tags:
      Environment: prod
  register: prod_subnets

- name: Find subnets whose name starts with web
  akamai_ddi.omniddi.ipam_subnet_info:
    filters:
      - field: name
        operator: STARTS_WITH
        value: web
"""

RETURN = r"""
subnets:
  description: The matching subnets, sorted by name.
  returned: always
  type: list
  elements: dict
  contains:
    id:
      description: Subnet id.
      type: int
    type:
      description: Always C(SUBNET).
      type: str
    parent_id:
      description: Id of the parent node.
      type: int
    name:
      description: Display name.
      type: str
    cidr:
      description: Network in CIDR form.
      type: str
    protocol:
      description: C(IPv4) or C(IPv6).
      type: str
    prefix_length:
      description: Prefix length.
      type: int
    status:
      description: C(ACTIVE), C(INACTIVE) or C(DEPRECATED).
      type: str
    vlan:
      description: VLAN label.
      type: str
    owner:
      description: Owner label.
      type: str
    description:
      description: Description.
      type: str
    business_unit_id:
      description: Owning business unit.
      type: int
    has_children:
      description: Whether the subnet holds child nodes.
      type: bool
    created_on:
      description: Creation time.
      type: str
    updated_on:
      description: Last update time.
      type: str
    tags:
      description: Single-value tags, own and inherited.
      type: dict
    tags_list:
      description: Multi-value tags, own and inherited.
      type: dict
"""

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.common import OmniDDIModule
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.ipam import (
    SUBNET,
    fetch_node_of_type,
    find_subnet_by_cidr,
    list_subnets,
    matches_tags,
    node_to_result,
    tag_filters_from,
)


def to_filter(item):
    return {"field": item["field"], "operator": item["operator"], "value": item.get("value")}


def find(client, params):
    if params["id"] is not None or params["cidr"]:
        if params["id"] is not None:
            node = fetch_node_of_type(client, params["id"], SUBNET)
        else:
            node = find_subnet_by_cidr(client, params["cidr"])
        nodes = [node] if node and matches_tags(node.get("tags"), params["tags"]) else []
    else:
        filters = [to_filter(item) for item in params["filters"] or []] + tag_filters_from(params["tags"])
        nodes = list_subnets(client, params["search"], filters, params["scope_node_id"])
    return [node_to_result(node, params["cidr"]) for node in nodes]


def main():
    module = OmniDDIModule(
        argument_spec=dict(
            id=dict(type="int"),
            cidr=dict(type="str"),
            search=dict(type="str"),
            scope_node_id=dict(type="int"),
            filters=dict(type="list", elements="dict", options=dict(
                field=dict(type="str", required=True),
                operator=dict(type="str", required=True, choices=[
                    "EQ", "NEQ", "CONTAINS", "NOT_CONTAINS", "STARTS_WITH", "ENDS_WITH", "IS_NULL", "NOT_NULL"]),
                value=dict(type="str"),
            )),
            tags=dict(type="dict"),
        ),
        mutually_exclusive=[("id", "cidr")],
    )
    subnets = module.run(lambda: find(module.client, module.params))
    module.exit(changed=False, subnets=subnets)


if __name__ == "__main__":
    main()
