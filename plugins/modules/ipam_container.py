#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

DOCUMENTATION = r"""
module: ipam_container
short_description: Manage OmniDDI IPAM network containers
version_added: 3.3.0
description:
  - Creates, updates and deletes IPAM network containers, the blocks that group subnets and other containers.
  - A container is identified by O(cidr) or O(id). Its CIDR and parent cannot change; delete and recreate it instead.
  - Options that are not set are left as they are in OmniDDI. Set O(description), O(vlan) or O(owner) to an empty
    string to clear them.
options:
  state:
    description: Whether the container should exist.
    type: str
    choices: [present, absent]
    default: present
  id:
    description: Id of an existing container. Use it instead of, or together with, O(cidr).
    type: int
  cidr:
    description:
      - Network address of the container in CIDR form, for example C(10.20.0.0/16) or C(2001:db8:100::/40).
      - Required to create a container. Host bits must not be set. Spellings of the same network are equal.
    type: str
  parent_id:
    description:
      - Id of the IPv4/IPv6 family node or the container to create the container in.
      - Required to create a container. It must be the immediate parent; the task fails and names the deeper
        container when one would hold the new container.
      - On an existing container it is only checked; a parent further up the tree also matches.
    type: int
  name:
    description: Display name. Required to create a container.
    type: str
  description:
    description: Free-text description.
    type: str
  vlan:
    description: VLAN label.
    type: str
  owner:
    description: Owner label.
    type: str
  business_unit_id:
    description:
      - Business unit that owns the container. Defaults to the parent's. Cannot be changed later.
    type: int
  reparent_children:
    description:
      - With O(state=absent), move the container's child networks up to its parent before deleting it.
      - Without it OmniDDI refuses to delete a container that has children.
    type: bool
    default: false
  force:
    description:
      - With O(state=absent), skip the module's own check for child networks and let OmniDDI decide.
    type: bool
    default: false
extends_documentation_fragment:
  - akamai_ddi.omniddi.connection
  - akamai_ddi.omniddi.connection.APPROVAL
  - akamai_ddi.omniddi.connection.TAGS
attributes:
  check_mode:
    description: Reports what would change without changing it.
    support: full
  diff_mode:
    description: Returns the container before and after the change.
    support: full
notes:
  - Tags use the C(NETWORK_CONTAINER) tag definitions. Containers below inherit them.
author:
  - Akamai-DDI OmniDDI Team (@Akamai-DDI)
"""

EXAMPLES = r"""
- name: Find the IPv4 family node
  akamai_ddi.omniddi.ipam_node_info:
    protocol: IPv4
  register: ipv4

- name: Create a regional container
  akamai_ddi.omniddi.ipam_container:
    parent_id: "{{ ipv4.node.id }}"
    cidr: 10.20.0.0/16
    name: EMEA
    owner: network-team
    tags:
      Environment: prod

- name: Delete it, moving its subnets up a level
  akamai_ddi.omniddi.ipam_container:
    cidr: 10.20.0.0/16
    state: absent
    reparent_children: true
"""

RETURN = r"""
id:
  description: Id of the container. Null when it does not exist.
  returned: always
  type: int
container:
  description: The container after the task. Empty when it does not exist.
  returned: always
  type: dict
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
      description: Prefix length of the network.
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
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import OmniDDIError
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.ipam import (
    CONTAINER,
    check_network_address,
    children,
    deepest_container_below,
    fetch_node,
    fetch_node_of_type,
    node_prefix,
    node_to_result,
    parent_matches,
    parse_prefix,
    check_managed_tags,
    plan_and_apply_tags,
    predict_tags,
    resolve_cidr,
    same_network,
    with_own_tags,
)
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.lifecycle import WriteSpec, exists_by

TAG_TYPE = "NETWORK_CONTAINER"
TEXT_FIELDS = ("description", "vlan", "owner")


def find_container(client, params):
    if params["id"] is not None:
        node = fetch_node_of_type(client, params["id"], CONTAINER)
        if node and params["cidr"] and not same_network(node_prefix(node), parse_prefix(params["cidr"])):
            raise OmniDDIError("Container %s holds %s, not %s" % (params["id"], node.get("cidr"), params["cidr"]))
        return node
    return resolve_cidr(client, params["cidr"], CONTAINER)


def read_result(client, node_id):
    return with_own_tags(client, TAG_TYPE, node_to_result(fetch_node_of_type(client, node_id, CONTAINER)))


def create(module):
    params, client = module.params, module.client
    for name in ("parent_id", "name", "cidr"):
        if params[name] is None:
            module.fail("%s is required to create a container" % name)
    network = check_network_address(params["cidr"])
    deeper = deepest_container_below(client, params["parent_id"], network)
    if deeper is not None:
        module.fail("OmniDDI would place %s under container %s (id %s, %s), not under parent_id %s. Set parent_id = "
                    "%s. Nothing was created." % (network, deeper.get("label"), deeper["id"], deeper.get("cidr"),
                                                  params["parent_id"], deeper["id"]))
    body = {"parent_id": params["parent_id"], "name": params["name"], "cidr": params["cidr"].strip()}
    for key in TEXT_FIELDS + ("business_unit_id",):
        if params[key] is not None:
            body[key] = params[key]
    predicted = predict_tags({"id": None, "type": CONTAINER, "parent_id": params["parent_id"], "name": params["name"],
                              "cidr": str(network), "description": params["description"], "vlan": params["vlan"],
                              "owner": params["owner"], "business_unit_id": params["business_unit_id"]}, params)
    if module.check_mode:
        return predicted

    def lookup():
        return (resolve_cidr(client, str(network), CONTAINER) or {}).get("id")

    outcome = module.lifecycle().write(WriteSpec("POST", "/ipam/containers", body, recover=lookup))
    for warning in outcome.warnings:
        module.warn(warning)
    node_id = outcome.resolve_id(lookup, "id")
    plan_and_apply_tags(module, TAG_TYPE, node_id)
    return read_result(client, node_id)


def update(module, node, before):
    params, client = module.params, module.client
    if not parent_matches(client, params["parent_id"], node):
        module.fail("Container %s is under node %s, not %s; parent_id cannot change. Delete and recreate the container "
                    "to move it." % (node["id"], node.get("parentId"), params["parent_id"]))
    if params["business_unit_id"] is not None and params["business_unit_id"] != node.get("businessUnitId"):
        module.fail("business_unit_id cannot change on an existing container (it is %s)" % node.get("businessUnitId"))
    changes = {}
    if params["name"] is not None and params["name"] != node.get("label"):
        changes["name"] = params["name"]
    for key in TEXT_FIELDS:
        if params[key] is not None and params[key] != (node.get(key) or ""):
            changes[key] = params[key]
    if changes and not module.check_mode:
        body = {"name": changes.get("name", node.get("label"))}
        body.update((key, changes.get(key, node.get(key) or "")) for key in TEXT_FIELDS)
        module.lifecycle().write(WriteSpec("PUT", "/ipam/containers/%s" % node["id"], body))
    tag_changes = plan_and_apply_tags(module, TAG_TYPE, node["id"])
    changed = bool(changes or tag_changes)
    if module.check_mode or not changed:
        return changed, predict_tags(dict(before, **{key: value or None for key, value in changes.items()}), params)
    return changed, read_result(client, node["id"])


def delete(module, node):
    params, client = module.params, module.client
    if node.get("hasChildren") and not params["reparent_children"] and not params["force"]:
        count = len(children(client, node["id"]))
        if count:
            module.fail("Container %s still holds %d child network(s). Set reparent_children=true to move them to its "
                        "parent, or force=true to let OmniDDI decide." % (node["id"], count))
    if module.check_mode:
        return
    path = "/ipam/containers/%s" % node["id"]
    if params["reparent_children"]:
        path += "?reparent_children=true"
    module.lifecycle().delete(WriteSpec("DELETE", path), exists_by(lambda: fetch_node(client, node["id"])))


def run(module):
    params, client = module.params, module.client
    node = find_container(client, params)
    before = with_own_tags(client, TAG_TYPE, node_to_result(node)) if node else {}
    if params["state"] == "absent":
        if node is None:
            return dict(changed=False, id=None, container={})
        delete(module, node)
        return dict(changed=True, id=node["id"], container={}, diff={"before": before, "after": {}})
    check_managed_tags(module, TAG_TYPE, node["id"] if node else None)
    if node is None:
        after = create(module)
        return dict(changed=True, id=after["id"], container=after, diff={"before": {}, "after": after})
    changed, after = update(module, node, before)
    return dict(changed=changed, id=node["id"], container=after, diff={"before": before, "after": after})


def main():
    argument_spec = dict(
        id=dict(type="int"),
        cidr=dict(type="str"),
        parent_id=dict(type="int"),
        name=dict(type="str"),
        description=dict(type="str"),
        vlan=dict(type="str"),
        owner=dict(type="str"),
        business_unit_id=dict(type="int"),
        reparent_children=dict(type="bool", default=False),
        force=dict(type="bool", default=False),
    )
    argument_spec.update(STATE_ARGS)
    argument_spec.update(APPROVAL_ARGS)
    argument_spec.update(TAG_ARGS)
    module = OmniDDIModule(argument_spec=argument_spec, required_one_of=[("id", "cidr")])
    result = module.run(lambda: run(module))
    module.exit(**result)


if __name__ == "__main__":
    main()
