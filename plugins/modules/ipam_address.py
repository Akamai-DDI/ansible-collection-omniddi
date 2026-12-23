#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

DOCUMENTATION = r"""
module: ipam_address
short_description: Record or allocate IP addresses in OmniDDI IPAM subnets
version_added: 3.3.0
description:
  - Records a specific address in an IPAM subnet, or allocates the lowest free address for a hostname.
  - When allocating, the hostname identifies the address on later runs, so running the task again returns the same
    address instead of allocating another.
  - OmniDDI picks the lowest free host address outside the subnet's DHCP pools and never hands the same address to
    two callers.
options:
  state:
    description:
      - V(present) records or allocates the address.
      - V(absent) changes nothing, because OmniDDI has no API to release an address. It returns the address, if one
        is held, with a warning; free it in the OmniDDI web interface.
    type: str
    choices: [present, absent]
    default: present
  subnet_id:
    description: Id of the IPAM subnet. Set this or O(subnet_cidr).
    type: int
  subnet_cidr:
    description: CIDR of the IPAM subnet, for example C(10.20.1.0/24).
    type: str
  name:
    description:
      - Hostname or FQDN to record on the address. Compared without case and without a trailing dot.
      - Required unless O(ip_address) is set.
    type: str
  ip_address:
    description:
      - Specific address to record. Without it the next free address is allocated for O(name).
    type: str
  exclude:
    description:
      - Addresses never to allocate. At most 100. Used only when an address is allocated.
    type: list
    elements: str
extends_documentation_fragment:
  - akamai_ddi.omniddi.connection
  - akamai_ddi.omniddi.connection.APPROVAL
attributes:
  check_mode:
    description: Reports what would change without changing it. When allocating, reports the address that is free now.
    support: full
  diff_mode:
    description: Returns the address before and after the change.
    support: full
author:
  - Akamai-DDI OmniDDI Team (@Akamai-DDI)
"""

EXAMPLES = r"""
- name: Allocate an address for a new VM
  akamai_ddi.omniddi.ipam_address:
    subnet_cidr: 10.20.1.0/24
    name: web-01.example.com
  register: web01

- name: Use it
  ansible.builtin.debug:
    msg: "{{ web01.address.ip_address }}"

- name: Record an address that is already in use
  akamai_ddi.omniddi.ipam_address:
    subnet_id: 1234
    ip_address: 10.20.1.5
    name: legacy-db.example.com
"""

RETURN = r"""
id:
  description: Id of the address record. Null when no address is held.
  returned: always
  type: int
address:
  description: The address record. Empty when no address is held.
  returned: always
  type: dict
  contains:
    id:
      description: Address record id.
      type: int
    ip_address:
      description: The IP address. Null in check mode when no address is free.
      type: str
    name:
      description: Hostname recorded on the address.
      type: str
    subnet_id:
      description: Id of the subnet.
      type: int
    subnet_cidr:
      description: CIDR of the subnet.
      type: str
    status:
      description: Address status, for example C(Used).
      type: str
"""

import ipaddress

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.common import (
    APPROVAL_ARGS,
    STATE_ARGS,
    OmniDDIModule,
    canonical_ip,
)
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.ipam import (
    SUBNET,
    check_network_address,
    fetch_node_of_type,
    find_subnet_by_cidr,
    next_free_ips,
    node_prefix,
)
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.ipam_addresses import (
    address_to_result,
    allocate_next,
    find_by_ip,
    find_by_name,
    normalize_name,
    record_static,
)


def is_ip(value):
    try:
        ipaddress.ip_address(str(value).strip())
    except ValueError:
        return False
    return True


def resolve_subnet(module):
    params, client = module.params, module.client
    if params["subnet_id"] is not None:
        node = fetch_node_of_type(client, params["subnet_id"], SUBNET)
    else:
        node = find_subnet_by_cidr(client, check_network_address(params["subnet_cidr"]))
    if node is None:
        module.fail("No IPAM subnet matches %s" % (params["subnet_id"] or params["subnet_cidr"]))
    return node["id"], str(node_prefix(node)) if node_prefix(node) else node.get("cidr")


def find_held(module, subnet_id):
    params, client = module.params, module.client
    if params["ip_address"]:
        return find_by_ip(client, subnet_id, params["ip_address"])
    rows = find_by_name(client, subnet_id, params["name"])
    if len(rows) > 1:
        module.warn("%d addresses in subnet %s are recorded for %s; returning the one with the lowest id." % (
            len(rows), subnet_id, params["name"]))
    return rows[0] if rows else None


def check_hostname(module, held):
    name = module.params["name"]
    if name and normalize_name(held.get("hostname")) != normalize_name(name):
        module.warn("%s is recorded for %r, not %r. OmniDDI has no API to rename an address record; change it in "
                    "OmniDDI." % (held.get("ipAddress"), held.get("hostname"), name))


def preview(module, subnet_id, subnet_cidr):
    params = module.params
    if params["ip_address"]:
        ip = canonical_ip(params["ip_address"])
    else:
        free = next_free_ips(module.client, subnet_id, 1, params["exclude"])
        if not free:
            module.fail("No free address in subnet %s (%s)" % (subnet_id, subnet_cidr))
        ip = free[0]
    return {"id": None, "ip_address": ip, "name": params["name"], "subnet_id": subnet_id, "subnet_cidr": subnet_cidr,
            "status": "Used"}


def take(module, subnet_id):
    params, client = module.params, module.client
    lifecycle = module.lifecycle()
    if params["ip_address"]:
        outcome = record_static(lifecycle, client, subnet_id, params["ip_address"], params["name"])
    else:
        outcome = allocate_next(lifecycle, client, subnet_id, params["name"], params["exclude"])
    for warning in outcome.warnings:
        module.warn(warning)
    return outcome.record


def run(module):
    params = module.params
    if not params["ip_address"] and not params["name"]:
        module.fail("name is required unless ip_address is set")
    for item in [params["ip_address"]] + list(params["exclude"] or []):
        if item and not is_ip(item):
            module.fail("%r is not an IP address" % item)
    subnet_id, subnet_cidr = resolve_subnet(module)
    held = find_held(module, subnet_id)
    before = address_to_result(held, subnet_cidr) if held else {}
    if params["state"] == "absent":
        if held:
            module.warn("IP address %s is left allocated: OmniDDI has no API to release an address. Free it in "
                        "OmniDDI." % before["ip_address"])
        return dict(changed=False, id=before.get("id"), address=before)
    if held:
        check_hostname(module, held)
        return dict(changed=False, id=before["id"], address=before, diff={"before": before, "after": before})
    after = preview(module, subnet_id, subnet_cidr) if module.check_mode else address_to_result(
        take(module, subnet_id), subnet_cidr)
    return dict(changed=True, id=after["id"], address=after, diff={"before": {}, "after": after})


def main():
    argument_spec = dict(
        subnet_id=dict(type="int"),
        subnet_cidr=dict(type="str"),
        name=dict(type="str"),
        ip_address=dict(type="str"),
        exclude=dict(type="list", elements="str"),
    )
    argument_spec.update(STATE_ARGS)
    argument_spec.update(APPROVAL_ARGS)
    module = OmniDDIModule(argument_spec=argument_spec, required_one_of=[("subnet_id", "subnet_cidr")],
                           mutually_exclusive=[("subnet_id", "subnet_cidr"), ("ip_address", "exclude")])
    result = module.run(lambda: run(module))
    module.exit(**result)


if __name__ == "__main__":
    main()
