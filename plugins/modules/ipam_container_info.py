#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

DOCUMENTATION = r"""
module: ipam_container_info
short_description: List OmniDDI IPAM network containers
version_added: 3.3.0
description:
  - Returns IPAM network containers, either one by O(id) or O(cidr), or all containers under a node.
options:
  id:
    description: Return only the container with this id.
    type: int
  cidr:
    description: Return only the container with this CIDR. Spellings of the same network are equal.
    type: str
  parent_id:
    description: Start below this node. Without it the whole IP space is searched.
    type: int
  recursive:
    description: Also return containers nested in other containers.
    type: bool
    default: true
  search:
    description: Return only containers whose name, CIDR, owner or description contains this text, ignoring case.
    type: str
  tags:
    description:
      - Return only containers with these tag values, as a mapping of tag name to value. Inherited values count.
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
- name: List production containers
  akamai_ddi.omniddi.ipam_container_info:
    tags:
      Environment: prod
  register: prod

- name: Look one up by CIDR
  akamai_ddi.omniddi.ipam_container_info:
    cidr: 10.20.0.0/16
"""

RETURN = r"""
containers:
  description: The matching containers, sorted by id.
  returned: always
  type: list
  elements: dict
  contains:
    id:
      description: Container id.
      type: int
    type:
      description: Always C(CONTAINER).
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
      description: Whether the container holds other networks.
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
    CONTAINER,
    fetch_node_of_type,
    matches_search,
    matches_tags,
    node_to_result,
    resolve_cidr,
    walk_containers,
)


def list_containers(client, params):
    if params["id"] is not None or params["cidr"]:
        if params["id"] is not None:
            node = fetch_node_of_type(client, params["id"], CONTAINER)
        else:
            node = resolve_cidr(client, params["cidr"], CONTAINER)
        nodes = [node] if node and matches_search(node, params["search"]) and matches_tags(
            node.get("tags"), params["tags"]) else []
    else:
        nodes = walk_containers(client, params["parent_id"], params["recursive"], params["search"], params["tags"])
    return [node_to_result(node, params["cidr"]) for node in nodes]


def main():
    module = OmniDDIModule(
        argument_spec=dict(
            id=dict(type="int"),
            cidr=dict(type="str"),
            parent_id=dict(type="int"),
            recursive=dict(type="bool", default=True),
            search=dict(type="str"),
            tags=dict(type="dict"),
        ),
        mutually_exclusive=[("id", "cidr")],
    )
    containers = module.run(lambda: list_containers(module.client, module.params))
    module.exit(changed=False, containers=containers)


if __name__ == "__main__":
    main()
