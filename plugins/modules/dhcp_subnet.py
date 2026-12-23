#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

DOCUMENTATION = r"""
module: dhcp_subnet
short_description: Serve DHCP on an OmniDDI IPAM subnet
version_added: 3.3.0
description:
  - Turns an existing IPAM subnet into a DHCP subnet of a DHCP server group, and manages its pools, options,
    lease time, DDNS and client classes.
  - V(state=absent) stops serving DHCP. The IPAM subnet, its addresses, reservations and tags stay.
  - Options that are not set are left as they are. Lists that are set (O(pools), O(option_data),
    O(client_class_ids)) replace the current list; set one to an empty list to remove all entries.
  - The changes are pushed to the DHCP servers by agent tasks; the module waits for them.
options:
  state:
    description: Whether the subnet should serve DHCP.
    type: str
    choices: [present, absent]
    default: present
  subnet_id:
    description: Id of the IPAM subnet. Set this or O(cidr).
    type: int
  cidr:
    description: CIDR of the IPAM subnet, for example C(10.20.1.0/24).
    type: str
  server_group_id:
    description:
      - DHCP server group to serve the subnet. Required with O(state=present).
      - The group needs an active primary DHCP server with a mapped agent. A subnet cannot move to another group;
        remove DHCP with O(state=absent) first.
    type: int
  pools:
    description: Dynamic address pools, in order.
    type: list
    elements: dict
    suboptions:
      pool:
        description: Address range such as C(10.20.1.100-10.20.1.199). Whitespace is ignored.
        type: str
        required: true
      name:
        description: Pool name.
        type: str
      client_class_id:
        description: Client class allowed to use the pool.
        type: int
      option_data:
        description: DHCP options for the pool, with the same keys as O(option_data).
        type: list
        elements: dict
        suboptions:
          code:
            description: Option code.
            type: int
            required: true
          data:
            description: Option value.
            type: str
            required: true
          name:
            description: Option name.
            type: str
          space:
            description: Option space, C(dhcp4) or C(dhcp6).
            type: str
          csv_format:
            description: Whether the data is comma-separated values.
            type: bool
          data_type:
            description: Option data type.
            type: str
  option_data:
    description:
      - DHCP options for the subnet, in order. Compared by code and data, and by the other keys where OmniDDI
        returns them.
    type: list
    elements: dict
    suboptions:
      code:
        description: Option code, for example V(6) for domain name servers.
        type: int
        required: true
      data:
        description: Option value, for example C(10.0.0.53, 10.0.1.53).
        type: str
        required: true
      name:
        description: Option name. OmniDDI fills it from the code when not set.
        type: str
      space:
        description: Option space, C(dhcp4) or C(dhcp6).
        type: str
      csv_format:
        description: Whether O(option_data[].data) is comma-separated values.
        type: bool
      data_type:
        description: Option data type. OmniDDI fills it from the code when not set.
        type: str
  lease_time:
    description: Lease time in O(lease_time_unit) units.
    type: int
  lease_time_unit:
    description: Unit of O(lease_time).
    type: str
    choices: [secs, mins, hrs, days]
  enable_dhcp_service:
    description: Whether the DHCP servers hand out leases in the subnet.
    type: bool
  enable_ddns:
    description: Whether DHCP clients in the subnet get dynamic DNS updates.
    type: bool
  ddns_config:
    description:
      - Dynamic DNS settings as a mapping, for example with the keys C(ddns_ns_server), C(secure_updates) and
        C(tsig_key_id).
      - Only the keys given are compared. Reference TSIG keys by C(tsig_key_id); OmniDDI strips inline key material.
    type: dict
  vlan_id:
    description: Id of the OmniDDI DHCP VLAN object to map to the subnet. This is not the IPAM VLAN label.
    type: int
  client_class_ids:
    description: Client classes mapped to the subnet.
    type: list
    elements: int
  force:
    description:
      - With O(state=absent), stop serving DHCP even when host reservations or active leases remain.
    type: bool
    default: false
extends_documentation_fragment:
  - akamai_ddi.omniddi.connection
  - akamai_ddi.omniddi.connection.APPROVAL
attributes:
  check_mode:
    description: Reports what would change without changing it.
    support: full
  diff_mode:
    description: Returns the DHCP subnet before and after the change.
    support: full
author:
  - Akamai-DDI OmniDDI Team (@Akamai-DDI)
"""

EXAMPLES = r"""
- name: Find the DHCP server group
  akamai_ddi.omniddi.server_group_info:
    name: dhcp-emea
    type: dhcp
  register: group

- name: Serve DHCP on a subnet
  akamai_ddi.omniddi.dhcp_subnet:
    cidr: 10.20.1.0/24
    server_group_id: "{{ group.server_groups[0].id }}"
    pools:
      - pool: 10.20.1.100-10.20.1.199
    option_data:
      - code: 3
        data: 10.20.1.1
      - code: 6
        data: 10.0.0.53, 10.0.1.53
    lease_time: 8
    lease_time_unit: hrs
    approval_mode: wait

- name: Stop serving DHCP, keeping the IPAM subnet
  akamai_ddi.omniddi.dhcp_subnet:
    cidr: 10.20.1.0/24
    state: absent
"""

RETURN = r"""
id:
  description: Id of the subnet. Null when the IPAM subnet does not exist.
  returned: always
  type: int
dhcp_subnet:
  description: The DHCP configuration after the task. Empty when the subnet does not serve DHCP.
  returned: always
  type: dict
  contains:
    id:
      description: Subnet id, the same as the IPAM subnet id.
      type: int
    subnet_id:
      description: IPAM subnet id.
      type: int
    server_group_id:
      description: DHCP server group serving the subnet.
      type: int
    cidr:
      description: Subnet CIDR.
      type: str
    is_dhcp6:
      description: Whether this is a DHCPv6 subnet.
      type: bool
    pools:
      description: Address pools as OmniDDI stores them.
      type: list
      elements: dict
    option_data:
      description: Subnet options as OmniDDI stores them.
      type: list
      elements: dict
    lease_time:
      description: Lease time.
      type: int
    lease_time_unit:
      description: Lease time unit.
      type: str
    enable_dhcp_service:
      description: Whether leases are handed out.
      type: bool
    enable_ddns:
      description: Whether dynamic DNS is on.
      type: bool
    ddns_config:
      description: Dynamic DNS settings.
      type: dict
    vlan_id:
      description: Mapped DHCP VLAN object id.
      type: int
    view_id:
      description: Associated DNS view id.
      type: int
    client_class_ids:
      description: Mapped client class ids.
      type: list
      elements: int
    kea_subnet_id:
      description: Subnet id on the Kea servers.
      type: int
    shared_network_id:
      description: Shared network the subnet belongs to.
      type: int
    created_on:
      description: Creation time.
      type: str
    updated_on:
      description: Last update time.
      type: str
"""

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.common import APPROVAL_ARGS, STATE_ARGS, OmniDDIModule
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.dhcp import (
    OPTION_ARGS,
    POOL_ARGS,
    check_pool_range,
    count_dependents,
    dhcp_subnet_to_result,
    fetch_dhcp_subnet,
    settings_changes,
)
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import APIError, OmniDDIError
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.ipam import (
    SUBNET,
    check_network_address,
    fetch_node_of_type,
    find_subnet_by_cidr,
    has_dhcp_config,
)
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.lifecycle import WriteSpec, exists_by


def find_node(module):
    params, client = module.params, module.client
    if params["subnet_id"] is not None:
        return fetch_node_of_type(client, params["subnet_id"], SUBNET)
    return find_subnet_by_cidr(client, check_network_address(params["cidr"]))


def predict(before, node, params, body):
    after = dict(before) if before else {"id": node["id"], "subnet_id": node["id"], "cidr": node.get("cidr"),
                                         "server_group_id": params["server_group_id"], "pools": [],
                                         "option_data": [], "client_class_ids": []}
    after.update((key, value) for key, value in body.items() if key != "ddns_config")
    if "ddns_config" in body:
        after["ddns_config"] = dict(after.get("ddns_config") or {}, **body["ddns_config"])
    return after


def promote(module, node):
    params, client = module.params, module.client
    node_id, group = node["id"], params["server_group_id"]

    def matches(details):
        return details.get("server_group_id") == group and (details.get("ipam_node") or {}).get(
            "attach_node_id") == node_id

    def recover():
        dto = fetch_dhcp_subnet(client, node_id)
        return node_id if dto and dto.get("serverGroupId") == group else None

    lifecycle = module.lifecycle()
    spec = WriteSpec("PUT", "/ipam/subnets/%s" % node_id, {"server_group_id": group}, action_type="create_subnet",
                     match=matches, recover=recover, op="create")
    try:
        outcome = lifecycle.write(spec)
    except APIError as err:
        if err.status == 400 and has_dhcp_config(client, node_id):
            raise OmniDDIError("The IPAM subnet %s already serves DHCP; it was set up while this task ran." % node_id)
        raise
    for warning in outcome.warnings:
        module.warn(warning)
    lifecycle.converge(outcome)
    dto = fetch_dhcp_subnet(client, node_id)
    if dto is None:
        raise OmniDDIError("OmniDDI accepted the request but subnet %s does not serve DHCP yet" % node_id)
    return dto


def write_settings(module, subnet_id, body):
    lifecycle = module.lifecycle()
    spec = WriteSpec("PUT", "/dhcp/subnets/%s" % subnet_id, body, action_type="update_subnet",
                     match=lambda details: details.get("subnet_id") == subnet_id)
    lifecycle.converge(lifecycle.write(spec))


def present(module, node, dto):
    params, client = module.params, module.client
    if params["server_group_id"] is None:
        module.fail("server_group_id is required with state=present")
    before = dhcp_subnet_to_result(dto) if dto else {}
    if dto and dto.get("serverGroupId") != params["server_group_id"]:
        module.fail("Subnet %s is served by server group %s, not %s. OmniDDI cannot move a subnet between groups; "
                    "remove DHCP with state=absent, then add it again." % (node["id"], dto.get("serverGroupId"),
                                                                           params["server_group_id"]))
    body = settings_changes(params, dto)
    if module.check_mode:
        return bool(body) or dto is None, before, predict(before, node, params, body)
    if dto is None:
        dto = promote(module, node)
        body = settings_changes(params, dto)
    if body:
        write_settings(module, node["id"], body)
    if not body and before:
        return False, before, before
    return True, before, dhcp_subnet_to_result(fetch_dhcp_subnet(client, node["id"]))


def absent(module, node, dto):
    client = module.client
    node_id = node["id"]
    if not module.params["force"]:
        reservations, leases = count_dependents(client, node_id)
        if reservations or leases:
            module.fail("Refusing to stop DHCP on subnet %s: it still has %d host reservation(s) and %d active "
                        "lease(s). Remove them first, or set force=true." % (node_id, reservations, leases))
    if module.check_mode:
        return
    spec = WriteSpec("DELETE", "/ipam/networks/%s/dhcp-config" % node_id, action_type="delete_subnet",
                     match=lambda details: details.get("subnet_id") == node_id and bool(details.get("keep_in_ipam")))
    module.lifecycle().delete(spec, exists_by(lambda: fetch_dhcp_subnet(client, node_id)))


def run(module):
    params = module.params
    for pool in params["pools"] or []:
        check_pool_range(pool["pool"])
    node = find_node(module)
    if node is None:
        if params["state"] == "absent":
            return dict(changed=False, id=None, dhcp_subnet={})
        module.fail("No IPAM subnet matches %s. Create it with akamai_ddi.omniddi.ipam_subnet first." % (
            params["subnet_id"] or params["cidr"]))
    dto = fetch_dhcp_subnet(module.client, node["id"])
    if params["state"] == "absent":
        if dto is None:
            return dict(changed=False, id=node["id"], dhcp_subnet={})
        before = dhcp_subnet_to_result(dto)
        absent(module, node, dto)
        return dict(changed=True, id=node["id"], dhcp_subnet={}, diff={"before": before, "after": {}})
    changed, before, after = present(module, node, dto)
    return dict(changed=changed, id=node["id"], dhcp_subnet=after, diff={"before": before, "after": after})


def main():
    argument_spec = dict(
        subnet_id=dict(type="int"),
        cidr=dict(type="str"),
        server_group_id=dict(type="int"),
        pools=dict(type="list", elements="dict", options=POOL_ARGS),
        option_data=dict(type="list", elements="dict", options=OPTION_ARGS),
        lease_time=dict(type="int"),
        lease_time_unit=dict(type="str", choices=["secs", "mins", "hrs", "days"]),
        enable_dhcp_service=dict(type="bool"),
        enable_ddns=dict(type="bool"),
        ddns_config=dict(type="dict"),
        vlan_id=dict(type="int"),
        client_class_ids=dict(type="list", elements="int"),
        force=dict(type="bool", default=False),
    )
    argument_spec.update(STATE_ARGS)
    argument_spec.update(APPROVAL_ARGS)
    module = OmniDDIModule(argument_spec=argument_spec, required_one_of=[("subnet_id", "cidr")],
                           mutually_exclusive=[("subnet_id", "cidr")],
                           required_by={"lease_time_unit": "lease_time"})
    result = module.run(lambda: run(module))
    module.exit(**result)


if __name__ == "__main__":
    main()
