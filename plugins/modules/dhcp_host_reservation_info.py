#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

DOCUMENTATION = r"""
module: dhcp_host_reservation_info
short_description: List OmniDDI DHCP host reservations
version_added: 3.3.0
description:
  - Returns host reservations, optionally narrowed by id, name, subnet and tag values.
  - Tag filters run in OmniDDI.
options:
  id:
    description: Return only the reservation with this id.
    type: int
  name:
    description: Return only the reservation with exactly this name.
    type: str
  subnet_id:
    description: Return only reservations in this subnet.
    type: int
  subnet_cidr:
    description: Return only reservations in the subnet with this CIDR.
    type: str
  tags:
    description: Return only reservations with these tag values, as a mapping of tag name to value.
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
- name: List production reservations in a subnet
  akamai_ddi.omniddi.dhcp_host_reservation_info:
    subnet_cidr: 10.20.1.0/24
    tags:
      Environment: prod
  register: reservations
"""

RETURN = r"""
reservations:
  description: The matching reservations, sorted by id.
  returned: always
  type: list
  elements: dict
  contains:
    id:
      description: Reservation id.
      type: int
    name:
      description: Reservation name.
      type: str
    ip_address:
      description: Reserved address.
      type: str
    subnet_id:
      description: Subnet id.
      type: int
    subnet:
      description: Subnet CIDR.
      type: str
    server_group_id:
      description: DHCP server group serving the subnet.
      type: int
    identifier_type:
      description: C(Mac Address) or C(DUID).
      type: str
    identifier:
      description: MAC address or DUID.
      type: str
    mac_address:
      description: The identifier in lower-case colon form when it is a MAC address.
      type: str
    is_dhcp6:
      description: Whether this is a DHCPv6 reservation.
      type: bool
    description:
      description: Description.
      type: str
    tags:
      description: Single-value tags.
      type: dict
    tags_list:
      description: Multi-value tags.
      type: dict
"""

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.client import eq_filter
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.common import OmniDDIModule
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.dhcp import list_host_reservations
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.ipam import tag_filters_from


def find(client, params):
    filters = tag_filters_from(params["tags"])
    if params["id"] is not None:
        filters.insert(0, eq_filter("id", params["id"]))
    if params["name"]:
        filters.insert(0, eq_filter("name", params["name"]))
    subnet = params["subnet_id"] if params["subnet_id"] is not None else params["subnet_cidr"]
    rows = list_host_reservations(client, subnet, filters)
    rows = [row for row in rows if (params["name"] is None or row["name"] == params["name"]) and (
        params["id"] is None or row["id"] == params["id"])]
    return sorted(rows, key=lambda row: row["id"] or 0)


def main():
    module = OmniDDIModule(
        argument_spec=dict(
            id=dict(type="int"),
            name=dict(type="str"),
            subnet_id=dict(type="int"),
            subnet_cidr=dict(type="str"),
            tags=dict(type="dict"),
        ),
        mutually_exclusive=[("subnet_id", "subnet_cidr")],
    )
    reservations = module.run(lambda: find(module.client, module.params))
    module.exit(changed=False, reservations=reservations)


if __name__ == "__main__":
    main()
