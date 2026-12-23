#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

DOCUMENTATION = r"""
module: dhcp_host_reservation
short_description: Manage OmniDDI DHCP host reservations
version_added: 3.3.0
description:
  - Creates, updates and deletes host reservations. A reservation gives a MAC address or DUID a fixed address or,
    without an identifier, reserves an address in IPAM for a host.
  - A reservation is identified by its O(name), which is unique in OmniDDI, or by O(id).
  - Options that are not set are left as they are. Set O(description) to an empty string to clear it.
  - The changes are pushed to the DHCP servers by agent tasks; the module waits for them.
options:
  state:
    description: Whether the reservation should exist.
    type: str
    choices: [present, absent]
    default: present
  id:
    description: Id of an existing reservation. Lets O(name) be changed.
    type: int
  name:
    description: Reservation name, unique across OmniDDI. Required unless O(id) is set.
    type: str
  ip_address:
    description: Reserved address. Required to create a reservation.
    type: str
  subnet_id:
    description:
      - Subnet of the address. OmniDDI finds it from O(ip_address) when not set.
      - A reservation cannot move to another subnet; delete and recreate it instead.
    type: int
  subnet_cidr:
    description: CIDR of the subnet, as an alternative to O(subnet_id).
    type: str
  identifier_type:
    description: Kind of client identifier. Requires O(identifier).
    type: str
    choices: [Mac Address, DUID]
  identifier:
    description:
      - MAC address such as C(00:1a:2b:3c:4d:5e) (dashes are accepted) or DUID in hex. Requires O(identifier_type).
    type: str
  description:
    description: Free-text description.
    type: str
  options:
    description:
      - DHCP options for this host. OmniDDI does not return them, so a change to options alone is not detected;
        they are sent when the reservation is created or another field changes.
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
extends_documentation_fragment:
  - akamai_ddi.omniddi.connection
  - akamai_ddi.omniddi.connection.APPROVAL
  - akamai_ddi.omniddi.connection.TAGS
attributes:
  check_mode:
    description: Reports what would change without changing it.
    support: full
  diff_mode:
    description: Returns the reservation before and after the change.
    support: full
notes:
  - Tags use the C(HOST_RESERVATION) tag definitions.
author:
  - Akamai-DDI OmniDDI Team (@Akamai-DDI)
"""

EXAMPLES = r"""
- name: Reserve an address for a printer
  akamai_ddi.omniddi.dhcp_host_reservation:
    name: printer-3rd-floor
    ip_address: 10.20.1.20
    identifier_type: Mac Address
    identifier: 00-1A-2B-3C-4D-5E
    tags:
      Environment: prod
    approval_mode: wait

- name: Remove it
  akamai_ddi.omniddi.dhcp_host_reservation:
    name: printer-3rd-floor
    state: absent
"""

RETURN = r"""
id:
  description: Id of the reservation. Null when it does not exist.
  returned: always
  type: int
reservation:
  description: The reservation after the task. Empty when it does not exist.
  returned: always
  type: dict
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
      description: Own single-value tags.
      type: dict
    tags_list:
      description: Own multi-value tags.
      type: dict
"""

import ipaddress
import re

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.common import (
    APPROVAL_ARGS,
    STATE_ARGS,
    TAG_ARGS,
    OmniDDIModule,
    canonical_ip,
)
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.dhcp import (
    OPTION_ARGS,
    canonical_identifier,
    fetch_reservation,
    find_reservation_by_name,
    identifier_type_label,
    options_to_wire,
    reservation_holding,
    reservation_to_result,
    resolve_subnet_id,
)
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import OmniDDIError
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.ipam import (
    check_managed_tags,
    plan_and_apply_tags,
    predict_tags,
    with_own_tags,
)
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.lifecycle import WriteSpec, exists_by

TAG_TYPE = "HOST_RESERVATION"
MAC_PATTERN = re.compile(r"^([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$")
DUID_PATTERN = re.compile(r"^[0-9A-Fa-f:]+$")


def validate(module):
    params = module.params
    if params["id"] is None and not params["name"]:
        module.fail("name is required unless id is set")
    if params["ip_address"]:
        try:
            ipaddress.ip_address(params["ip_address"].strip())
        except ValueError:
            module.fail("ip_address %r is not an IP address" % params["ip_address"])
    pattern = {"Mac Address": MAC_PATTERN, "DUID": DUID_PATTERN}.get(params["identifier_type"])
    if pattern and not pattern.match(params["identifier"].strip()):
        module.fail("identifier %r is not a valid %s" % (params["identifier"], params["identifier_type"]))


def address_free(client, ip, own_id=None):
    def precheck():
        holder = reservation_holding(client, ip, own_id)
        if holder:
            raise OmniDDIError('Host reservation "%s" (id %s) already holds %s; OmniDDI would accept a second '
                               "reservation for it. Pick another address or remove that reservation." % (
                                   holder.get("name"), holder.get("id"), canonical_ip(ip)))
    return precheck


def read_result(client, reservation_id):
    return with_own_tags(client, TAG_TYPE, reservation_to_result(fetch_reservation(client, reservation_id)))


def create(module, subnet_id):
    params, client = module.params, module.client
    if not params["ip_address"]:
        module.fail("ip_address is required to create a reservation")
    name = params["name"]
    body = {"name": name, "ip_address": params["ip_address"].strip()}
    if subnet_id is not None:
        body["subnet_id"] = subnet_id
    if params["identifier_type"]:
        body.update(identifier_type=params["identifier_type"], identifier=params["identifier"].strip())
    if params["description"] is not None:
        body["description"] = params["description"]
    if params["options"] is not None:
        body["options"] = options_to_wire(params["options"])
    if module.check_mode:
        predicted = dict(reservation_to_result(dict(body, ip_address=canonical_ip(body["ip_address"]))), id=None)
        return predict_tags(predicted, params)

    def lookup():
        return (find_reservation_by_name(client, name) or {}).get("id")

    lifecycle = module.lifecycle()
    outcome = lifecycle.write(WriteSpec("POST", "/dhcp/reservations", body, action_type="create_host_reservation",
                                        match=lambda details: details.get("name") == name, recover=lookup,
                                        precheck=address_free(client, params["ip_address"])))
    for warning in outcome.warnings:
        module.warn(warning)
    reservation_id = outcome.resolve_id(lookup, "id")
    lifecycle.converge(outcome)
    plan_and_apply_tags(module, TAG_TYPE, reservation_id)
    return read_result(client, reservation_id)


def changed_fields(params, row):
    changes = {}
    if params["name"] and params["name"] != row.get("name"):
        changes["name"] = params["name"]
    if params["ip_address"] and canonical_ip(params["ip_address"]) != canonical_ip(row.get("ip_address")):
        changes["ip_address"] = params["ip_address"].strip()
    if params["description"] is not None and params["description"] != (row.get("description") or ""):
        changes["description"] = params["description"]
    if params["identifier_type"] and (
            params["identifier_type"] != identifier_type_label(row.get("identifier_type"))
            or canonical_identifier(params["identifier"]) != canonical_identifier(row.get("identifier"))):
        changes.update(identifier_type=params["identifier_type"], identifier=params["identifier"].strip())
    return changes


def update(module, row, subnet_id, before):
    params, client = module.params, module.client
    row_id = row["id"]
    if subnet_id is not None and subnet_id != row.get("subnet_id"):
        module.fail("Reservation %s is in subnet %s, not %s; it cannot move. Delete and recreate it." % (
            row_id, row.get("subnet_id"), subnet_id))
    changes = changed_fields(params, row)
    if changes and not module.check_mode:
        body = dict(changes)
        if params["options"] is not None:
            body["dhcp_options"] = options_to_wire(params["options"])
        precheck = address_free(client, changes["ip_address"], row_id) if "ip_address" in changes else None
        lifecycle = module.lifecycle()
        outcome = lifecycle.write(WriteSpec("PUT", "/dhcp/reservations/%s" % row_id, body,
                                            action_type="update_host_reservation", precheck=precheck,
                                            match=lambda details: details.get("host_reservation_id") == row_id))
        lifecycle.converge(outcome)
    tag_changes = plan_and_apply_tags(module, TAG_TYPE, row_id)
    changed = bool(changes or tag_changes)
    if module.check_mode or not changed:
        predicted = dict(before, **changes)
        if "ip_address" in changes:
            predicted["ip_address"] = canonical_ip(changes["ip_address"])
        return changed, predict_tags(predicted, params)
    return changed, read_result(client, row_id)


def delete(module, row):
    client = module.client
    row_id = row["id"]
    if module.check_mode:
        return
    spec = WriteSpec("DELETE", "/dhcp/reservations/%s" % row_id, action_type="delete_host_reservation",
                     match=lambda details: details.get("host_reservation_id") == row_id)
    module.lifecycle().delete(spec, exists_by(lambda: fetch_reservation(client, row_id)))


def run(module):
    validate(module)
    params, client = module.params, module.client
    if params["id"] is not None:
        row = fetch_reservation(client, params["id"])
    else:
        row = find_reservation_by_name(client, params["name"])
    before = with_own_tags(client, TAG_TYPE, reservation_to_result(row)) if row else {}
    if params["state"] == "absent":
        if row is None:
            return dict(changed=False, id=None, reservation={})
        delete(module, row)
        return dict(changed=True, id=row["id"], reservation={}, diff={"before": before, "after": {}})
    check_managed_tags(module, TAG_TYPE, row["id"] if row else None)
    subnet_id = params["subnet_id"]
    if params["subnet_cidr"]:
        subnet_id = resolve_subnet_id(client, params["subnet_cidr"])
        if subnet_id is None:
            module.fail("No IPAM subnet has CIDR %s" % params["subnet_cidr"])
    if row is None:
        after = create(module, subnet_id)
        return dict(changed=True, id=after["id"], reservation=after, diff={"before": {}, "after": after})
    changed, after = update(module, row, subnet_id, before)
    return dict(changed=changed, id=row["id"], reservation=after, diff={"before": before, "after": after})


def main():
    argument_spec = dict(
        id=dict(type="int"),
        name=dict(type="str"),
        ip_address=dict(type="str"),
        subnet_id=dict(type="int"),
        subnet_cidr=dict(type="str"),
        identifier_type=dict(type="str", choices=["Mac Address", "DUID"]),
        identifier=dict(type="str"),
        description=dict(type="str"),
        options=dict(type="list", elements="dict", options=OPTION_ARGS),
    )
    argument_spec.update(STATE_ARGS)
    argument_spec.update(APPROVAL_ARGS)
    argument_spec.update(TAG_ARGS)
    module = OmniDDIModule(argument_spec=argument_spec, mutually_exclusive=[("subnet_id", "subnet_cidr")],
                           required_together=[("identifier_type", "identifier")])
    result = module.run(lambda: run(module))
    module.exit(**result)


if __name__ == "__main__":
    main()
