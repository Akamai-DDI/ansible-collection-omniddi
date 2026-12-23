#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

DOCUMENTATION = r"""
module: ipam_next_free_ip_info
short_description: Find free IP addresses in an OmniDDI subnet
version_added: 3.3.0
description:
  - Returns the lowest free host addresses of a subnet, outside its DHCP pools, without reserving them.
  - The addresses returned by one call are distinct. Another client can take them before you do; use
    M(akamai_ddi.omniddi.ipam_address) to allocate an address safely.
options:
  subnet_id:
    description: Id of the subnet. Set this or O(subnet_cidr).
    type: int
  subnet_cidr:
    description: CIDR of the subnet, for example C(10.20.1.0/24).
    type: str
  count:
    description:
      - How many addresses to return, between 1 and 100. All or nothing; the list is empty when fewer are free.
    type: int
    default: 1
  exclude:
    description: Addresses never to return. At most 100.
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
- name: Find three free addresses
  akamai_ddi.omniddi.ipam_next_free_ip_info:
    subnet_cidr: 10.20.1.0/24
    count: 3
  register: free

- name: Show them
  ansible.builtin.debug:
    msg: "{{ free.addresses }}"
"""

RETURN = r"""
addresses:
  description: The free addresses, lowest first. Empty when not enough are free.
  returned: always
  type: list
  elements: str
ip_address:
  description: The first free address, or null.
  returned: always
  type: str
"""

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.common import OmniDDIModule
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.ipam import next_free_ips


def main():
    module = OmniDDIModule(
        argument_spec=dict(
            subnet_id=dict(type="int"),
            subnet_cidr=dict(type="str"),
            count=dict(type="int", default=1),
            exclude=dict(type="list", elements="str"),
        ),
        required_one_of=[("subnet_id", "subnet_cidr")],
        mutually_exclusive=[("subnet_id", "subnet_cidr")],
    )
    params = module.params
    subnet = params["subnet_id"] if params["subnet_id"] is not None else params["subnet_cidr"]
    addresses = module.run(lambda: next_free_ips(module.client, subnet, params["count"], params["exclude"]))
    module.exit(changed=False, addresses=addresses, ip_address=addresses[0] if addresses else None)


if __name__ == "__main__":
    main()
