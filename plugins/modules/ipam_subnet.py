#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

DOCUMENTATION = r"""
module: ipam_subnet
short_description: Manage OmniDDI IPAM subnets
version_added: 3.3.0
description:
  - Creates, updates and deletes planning-only IPAM subnets. Use M(akamai_ddi.omniddi.dhcp_subnet) to serve DHCP on one.
  - Give O(cidr) to manage a specific subnet, or O(parent_id), O(prefix_length) and O(name) to take the next free
    block of that size in a container. The name identifies the allocated subnet on later runs, so running the task
    again does not allocate a second block.
  - The CIDR, parent and business unit of a subnet cannot change. Options that are not set are left as they are;
    set O(description), O(owner) or O(vlan) to an empty string to clear them.
options:
  state:
    description: Whether the subnet should exist.
    type: str
    choices: [present, absent]
    default: present
  id:
    description: Id of an existing subnet.
    type: int
  cidr:
    description:
      - Network address of the subnet in CIDR form, for example C(10.20.1.0/24) or C(2001:db8:100:1::/64).
      - Host bits must not be set. Spellings of the same network are equal.
    type: str
  parent_id:
    description:
      - Container to create the subnet in. Without O(cidr) the subnet takes the next free block in this container.
      - With O(cidr) and no O(parent_id), OmniDDI places the subnet under the deepest container holding it.
      - On an existing subnet it is only checked; a container further up the tree also matches.
    type: int
  prefix_length:
    description:
      - Size of the block to allocate when O(cidr) is not set, for example V(24).
      - On an existing subnet it is only checked.
    type: int
  exclude:
    description:
      - CIDRs the allocated block must not overlap. At most 100. Used only when a block is allocated.
    type: list
    elements: str
  name:
    description:
      - Display name. Required when allocating. Defaults to the CIDR when a subnet is created by O(cidr).
    type: str
  description:
    description: Free-text description.
    type: str
  owner:
    description: Owner label.
    type: str
  vlan:
    description: VLAN label.
    type: str
  vlan_id:
    description: Numeric VLAN, stored as the VLAN label. Between 0 and 4094.
    type: int
  business_unit_id:
    description: Business unit that owns the subnet. Defaults to the parent's. Cannot be changed later.
    type: int
  force:
    description:
      - With O(state=absent), delete the subnet even when it serves DHCP. OmniDDI then also deletes its DHCP
        configuration, host reservations and leases.
    type: bool
    default: false
extends_documentation_fragment:
  - akamai_ddi.omniddi.connection
  - akamai_ddi.omniddi.connection.APPROVAL
  - akamai_ddi.omniddi.connection.TAGS
attributes:
  check_mode:
    description: Reports what would change without changing it. When allocating, reports the block that is free now.
    support: full
  diff_mode:
    description: Returns the subnet before and after the change.
    support: full
notes:
  - Tags use the C(SUBNET) tag definitions.
author:
  - Akamai-DDI OmniDDI Team (@Akamai-DDI)
"""

EXAMPLES = r"""
- name: Create a specific subnet
  akamai_ddi.omniddi.ipam_subnet:
    cidr: 10.20.1.0/24
    name: web-frontend
    vlan_id: 120
    tags:
      Environment: prod

- name: Take the next free /26 in a container; running it again keeps the same block
  akamai_ddi.omniddi.ipam_subnet:
    parent_id: 42
    prefix_length: 26
    name: app-tier-3
  register: app_subnet

- name: Delete a subnet that serves DHCP
  akamai_ddi.omniddi.ipam_subnet:
    cidr: 10.20.1.0/24
    state: absent
    force: true
"""

RETURN = r"""
id:
  description: Id of the subnet. Null when it does not exist.
  returned: always
  type: int
subnet:
  description: The subnet after the task. Empty when it does not exist.
  returned: always
  type: dict
  contains:
    id:
      description: Subnet id. It is also the id of its DHCP configuration.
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
    network_addr:
      description: Network address.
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
      description: Own single-value tags.
      type: dict
    tags_list:
      description: Own multi-value tags.
      type: dict
"""

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.common import (
    APPROVAL_ARGS,
    STATE_ARGS,
    TAG_ARGS,
    OmniDDIModule,
)
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import APIError, OmniDDIError
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.ipam import (
    SUBNET,
    check_network_address,
    fetch_node,
    fetch_node_of_type,
    find_subnet_by_cidr,
    find_subnet_by_name,
    has_dhcp_config,
    next_free_block,
    node_prefix,
    node_to_result,
    parent_matches,
    check_managed_tags,
    plan_and_apply_tags,
    predict_tags,
    protocol_of,
    same_network,
    with_own_tags,
)
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.lifecycle import WriteSpec, exists_by

TAG_TYPE = "SUBNET"
ALLOCATE_ATTEMPTS = 3


def subnet_result(client, node):
    prefix = node_prefix(node)
    result = node_to_result(node)
    result["network_addr"] = str(prefix.network_address) if prefix else None
    return with_own_tags(client, TAG_TYPE, result) if client is not None else result


def find_subnet(client, params):
    if params["id"] is not None:
        node = fetch_node_of_type(client, params["id"], SUBNET)
        if node and params["cidr"] and not same_network(node_prefix(node), check_network_address(params["cidr"])):
            raise OmniDDIError("Subnet %s holds %s, not %s" % (params["id"], node.get("cidr"), params["cidr"]))
        return node
    if params["cidr"]:
        return find_subnet_by_cidr(client, check_network_address(params["cidr"]))
    return find_subnet_by_name(client, params["name"], params["parent_id"])


def desired_vlan(params):
    return str(params["vlan_id"]) if params["vlan_id"] is not None else params["vlan"]


def create_body(params, network):
    body = {"network_addr": str(network.network_address), "prefix": network.prefixlen,
            "protocol": protocol_of(network)}
    for key in ("parent_id", "business_unit_id", "name", "description", "owner"):
        if params[key] is not None:
            body[key] = params[key]
    if desired_vlan(params) is not None:
        body["vlan"] = desired_vlan(params)
    return body


def post_subnet(module, network):
    client = module.client

    def lookup():
        return (find_subnet_by_cidr(client, network) or {}).get("id")

    outcome = module.lifecycle().write(WriteSpec("POST", "/ipam/subnets", create_body(module.params, network),
                                                 recover=lookup))
    for warning in outcome.warnings:
        module.warn(warning)
    return outcome.resolve_id(lookup, "id")


def allocate(module, block):
    params, client = module.params, module.client
    for _attempt in range(ALLOCATE_ATTEMPTS):
        try:
            return post_subnet(module, block)
        except APIError as err:
            if err.status != 400:
                raise
            try:
                again = next_free_block(client, params["parent_id"], params["prefix_length"], params["exclude"])
            except OmniDDIError:
                raise err
            if again is None or again == block:
                raise err
            block = again
    raise OmniDDIError("Another client took each free /%s chosen in container %s; nothing was created after %d "
                       "attempts." % (params["prefix_length"], params["parent_id"], ALLOCATE_ATTEMPTS))


def create(module):
    params, client = module.params, module.client
    if params["cidr"]:
        network = check_network_address(params["cidr"])
    else:
        network = next_free_block(client, params["parent_id"], params["prefix_length"], params["exclude"])
        if network is None:
            module.fail("No free /%s block in container %s" % (params["prefix_length"], params["parent_id"]))
    predicted = {"id": None, "type": SUBNET, "parent_id": params["parent_id"], "name": params["name"] or str(network),
                 "cidr": str(network), "network_addr": str(network.network_address), "protocol": protocol_of(network),
                 "prefix_length": network.prefixlen, "description": params["description"] or None,
                 "owner": params["owner"] or None, "vlan": desired_vlan(params) or None,
                 "business_unit_id": params["business_unit_id"]}
    if module.check_mode:
        return predict_tags(predicted, params)
    node_id = post_subnet(module, network) if params["cidr"] else allocate(module, network)
    plan_and_apply_tags(module, TAG_TYPE, node_id)
    return subnet_result(client, fetch_node_of_type(client, node_id, SUBNET))


def check_immutable(module, node):
    params = module.params
    if not parent_matches(module.client, params["parent_id"], node):
        module.fail("Subnet %s is under node %s, not %s; parent_id cannot change." % (
            node["id"], node.get("parentId"), params["parent_id"]))
    if params["business_unit_id"] is not None and params["business_unit_id"] != node.get("businessUnitId"):
        module.fail("business_unit_id cannot change on an existing subnet (it is %s)" % node.get("businessUnitId"))
    prefix = node_prefix(node)
    if params["prefix_length"] is not None and prefix is not None and params["prefix_length"] != prefix.prefixlen:
        module.fail("Subnet %s (%s) is a /%d, not a /%d" % (
            node["id"], prefix, prefix.prefixlen, params["prefix_length"]))


def update(module, node, before):
    params, client = module.params, module.client
    check_immutable(module, node)
    changes = {}
    if params["name"] is not None and params["name"] != node.get("label"):
        changes["name"] = params["name"]
    wanted = {"description": params["description"], "owner": params["owner"], "vlan": desired_vlan(params)}
    for key, value in wanted.items():
        if value is not None and value != (node.get(key) or ""):
            changes[key] = value
    if changes and not module.check_mode:
        body = dict((key, changes.get(key, node.get(key) or "")) for key in wanted)
        if params["name"] is not None:
            body["name"] = params["name"]
        module.lifecycle().write(WriteSpec("PUT", "/ipam/subnets/%s" % node["id"], body))
    tag_changes = plan_and_apply_tags(module, TAG_TYPE, node["id"])
    changed = bool(changes or tag_changes)
    if module.check_mode or not changed:
        return changed, predict_tags(dict(before, **{key: value or None for key, value in changes.items()}), params)
    return changed, subnet_result(client, fetch_node_of_type(client, node["id"], SUBNET))


def delete(module, node):
    client = module.client
    if not module.params["force"] and has_dhcp_config(client, node["id"]):
        module.fail("Subnet %s (%s) still has DHCP service configured (its configuration, reservations and leases). "
                    "Remove it with akamai_ddi.omniddi.dhcp_subnet state=absent first, or set force=true to delete "
                    "all of it." % (node["id"], node.get("cidr")))
    if not module.check_mode:
        module.lifecycle().delete(WriteSpec("DELETE", "/ipam/subnets/%s" % node["id"]),
                                  exists_by(lambda: fetch_node(client, node["id"])))


def validate(module):
    params = module.params
    if params["state"] == "present" and params["id"] is None and not params["cidr"]:
        missing = [name for name in ("parent_id", "prefix_length", "name") if params[name] is None]
        if missing:
            module.fail("Set cidr or id, or set parent_id, prefix_length and name to allocate the next free block "
                        "(missing: %s)" % ", ".join(missing))
    if params["state"] == "absent" and params["id"] is None and not params["cidr"] and not params["name"]:
        module.fail("Set id, cidr or name to identify the subnet to remove")
    if params["cidr"] and params["exclude"]:
        module.fail("exclude only applies when allocating; it cannot be used with cidr")
    if params["vlan_id"] is not None and not 0 <= params["vlan_id"] <= 4094:
        module.fail("vlan_id must be between 0 and 4094")


def run(module):
    validate(module)
    client = module.client
    node = find_subnet(client, module.params)
    before = subnet_result(client, node) if node else {}
    if module.params["state"] == "absent":
        if node is None:
            return dict(changed=False, id=None, subnet={})
        delete(module, node)
        return dict(changed=True, id=node["id"], subnet={}, diff={"before": before, "after": {}})
    check_managed_tags(module, TAG_TYPE, node["id"] if node else None)
    if node is None:
        after = create(module)
        return dict(changed=True, id=after["id"], subnet=after, diff={"before": {}, "after": after})
    changed, after = update(module, node, before)
    return dict(changed=changed, id=node["id"], subnet=after, diff={"before": before, "after": after})


def main():
    argument_spec = dict(
        id=dict(type="int"),
        cidr=dict(type="str"),
        parent_id=dict(type="int"),
        prefix_length=dict(type="int"),
        exclude=dict(type="list", elements="str"),
        name=dict(type="str"),
        description=dict(type="str"),
        owner=dict(type="str"),
        vlan=dict(type="str"),
        vlan_id=dict(type="int"),
        business_unit_id=dict(type="int"),
        force=dict(type="bool", default=False),
    )
    argument_spec.update(STATE_ARGS)
    argument_spec.update(APPROVAL_ARGS)
    argument_spec.update(TAG_ARGS)
    module = OmniDDIModule(argument_spec=argument_spec, mutually_exclusive=[("vlan", "vlan_id")])
    result = module.run(lambda: run(module))
    module.exit(**result)


if __name__ == "__main__":
    main()
