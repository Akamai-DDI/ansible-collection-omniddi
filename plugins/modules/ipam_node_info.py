#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

DOCUMENTATION = r"""
module: ipam_node_info
short_description: Look up a node of the OmniDDI IP space tree
version_added: 3.3.0
description:
  - Finds one IP space node, an IPv4/IPv6 family, a container or a subnet, by id, by CIDR or by protocol.
  - Use it to find the family node to create top-level containers in.
options:
  id:
    description: Node id.
    type: int
  cidr:
    description: CIDR held by the node. Spellings of the same network are equal.
    type: str
  protocol:
    description: Return the family node of this protocol.
    type: str
    choices: [IPv4, IPv6]
  type:
    description: Require the node to be of this type. With O(protocol) only V(FAMILY) is allowed.
    type: str
    choices: [FAMILY, CONTAINER, SUBNET]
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
- name: Find the IPv6 family node
  akamai_ddi.omniddi.ipam_node_info:
    protocol: IPv6
  register: ipv6

- name: Find whatever holds a CIDR
  akamai_ddi.omniddi.ipam_node_info:
    cidr: 10.20.0.0/16
"""

RETURN = r"""
found:
  description: Whether a node matched.
  returned: always
  type: bool
node:
  description: The node. Empty when none matched.
  returned: always
  type: dict
  contains:
    id:
      description: Node id.
      type: int
    type:
      description: C(ROOT), C(FAMILY), C(CONTAINER) or C(SUBNET).
      type: str
    parent_id:
      description: Id of the parent node.
      type: int
    name:
      description: Display name.
      type: str
    cidr:
      description: Network in CIDR form. Null for family nodes.
      type: str
    protocol:
      description: C(IPv4) or C(IPv6).
      type: str
    prefix_length:
      description: Prefix length.
      type: int
    status:
      description: Node status.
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
      description: Whether the node has children.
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
    FAMILY,
    SUBNET,
    fetch_node,
    fetch_node_of_type,
    find_family,
    find_subnet_by_cidr,
    node_to_result,
    resolve_cidr,
)


def find(module):
    params, client = module.params, module.client
    node_type = params["type"]
    if params["protocol"]:
        if node_type not in (None, FAMILY):
            module.fail("protocol finds family nodes; type must be FAMILY or unset")
        return find_family(client, params["protocol"])
    if params["cidr"]:
        if node_type == SUBNET:
            return find_subnet_by_cidr(client, params["cidr"])
        return resolve_cidr(client, params["cidr"], node_type)
    if node_type:
        return fetch_node_of_type(client, params["id"], node_type)
    return fetch_node(client, params["id"])


def main():
    module = OmniDDIModule(
        argument_spec=dict(
            id=dict(type="int"),
            cidr=dict(type="str"),
            protocol=dict(type="str", choices=["IPv4", "IPv6"]),
            type=dict(type="str", choices=["FAMILY", "CONTAINER", "SUBNET"]),
        ),
        required_one_of=[("id", "cidr", "protocol")],
        mutually_exclusive=[("id", "cidr", "protocol")],
    )
    node = module.run(lambda: find(module))
    module.exit(changed=False, found=node is not None,
                node=node_to_result(node, module.params["cidr"]) if node else {})


if __name__ == "__main__":
    main()
