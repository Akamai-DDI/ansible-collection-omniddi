#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

DOCUMENTATION = r"""
module: ipam_next_free_subnet_info
short_description: Find free blocks in an OmniDDI container
version_added: 3.3.0
description:
  - Returns the lowest free blocks of a prefix length in a container, without reserving them.
  - The blocks returned by one call never overlap. Another client can take them before you do; use
    M(akamai_ddi.omniddi.ipam_subnet) to allocate a block safely.
options:
  container_id:
    description: Id of the container. Set this or O(container_cidr).
    type: int
  container_cidr:
    description: CIDR of the container, for example C(10.20.0.0/16).
    type: str
  prefix_length:
    description: Prefix length of the blocks, longer than the container's.
    type: int
    required: true
  count:
    description:
      - How many blocks to return, between 1 and 100. All or nothing; the list is empty when fewer are free.
      - O(exclude) and O(count) together can name at most 101 blocks.
    type: int
    default: 1
  exclude:
    description: CIDRs the blocks must not overlap.
    type: list
    elements: str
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
- name: Find two free /26 blocks
  akamai_ddi.omniddi.ipam_next_free_subnet_info:
    container_cidr: 10.20.0.0/16
    prefix_length: 26
    count: 2
  register: blocks
"""

RETURN = r"""
cidrs:
  description: The free blocks, lowest first. Empty when not enough are free.
  returned: always
  type: list
  elements: str
cidr:
  description: The first free block, or null.
  returned: always
  type: str
network_addr:
  description: Network address of the first free block, or null.
  returned: always
  type: str
"""

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.common import OmniDDIModule
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.ipam import next_free_subnets


def main():
    module = OmniDDIModule(
        argument_spec=dict(
            container_id=dict(type="int"),
            container_cidr=dict(type="str"),
            prefix_length=dict(type="int", required=True),
            count=dict(type="int", default=1),
            exclude=dict(type="list", elements="str"),
        ),
        required_one_of=[("container_id", "container_cidr")],
        mutually_exclusive=[("container_id", "container_cidr")],
    )
    params = module.params
    container = params["container_id"] if params["container_id"] is not None else params["container_cidr"]
    cidrs = module.run(lambda: next_free_subnets(module.client, container, params["prefix_length"], params["count"],
                                                 params["exclude"]))
    first = cidrs[0] if cidrs else None
    module.exit(changed=False, cidrs=cidrs, cidr=first, network_addr=first.split("/")[0] if first else None)


if __name__ == "__main__":
    main()
