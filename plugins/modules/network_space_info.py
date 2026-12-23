#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

DOCUMENTATION = r"""
module: network_space_info
short_description: List OmniDDI network spaces
version_added: 3.3.0
description:
  - Returns OmniDDI network spaces, optionally narrowed by id, name or state.
  - The account needs the C(read_network_spaces) platform permission.
options:
  id:
    description: Return only the network space with this id.
    type: int
  name:
    description: Return only network spaces with exactly this name.
    type: str
  state:
    description: Return only network spaces in this state.
    type: str
    choices: [PROVISIONING, ACTIVE, INACTIVE, DELETING]
extends_documentation_fragment:
  - akamai_ddi.omniddi.connection
attributes:
  check_mode:
    description: Can run in check mode and return the same result.
    support: full
author:
  - Akamai-DDI OmniDDI Team (@Akamai-DDI)
"""

EXAMPLES = r"""
- name: Find the network space used for production
  akamai_ddi.omniddi.network_space_info:
    name: Production
  register: spaces

- name: Use its id
  ansible.builtin.debug:
    msg: "{{ spaces.network_spaces[0].id }}"
"""

RETURN = r"""
network_spaces:
  description: The matching network spaces, sorted by id.
  returned: always
  type: list
  elements: dict
  contains:
    id:
      description: Network space id.
      type: int
    name:
      description: Network space name.
      type: str
    description:
      description: Free-text description.
      type: str
    is_default:
      description: Whether this is the default network space.
      type: bool
    state:
      description: Provisioning state.
      type: str
    available:
      description: Whether the network space can be used now.
      type: bool
    server_count:
      description: Number of servers in the network space.
      type: int
"""

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.client import eq_filter
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.common import OmniDDIModule

SPACE_FIELDS = "id name description isDefault state available serverCount"
BY_ID_QUERY = "query NetworkSpaceByID($id: Int!) { networkSpaceById(id: $id) { %s } }" % SPACE_FIELDS
LIST_QUERY = """query NetworkSpaces($pagination: PaginationInput) {
  networkSpacesPaginated(pagination: $pagination) {
    items { %s }
    total
    hasMore
  }
}""" % SPACE_FIELDS


def to_result(item):
    return {
        "id": item.get("id"),
        "name": item.get("name"),
        "description": item.get("description"),
        "is_default": item.get("isDefault"),
        "state": item.get("state"),
        "available": item.get("available"),
        "server_count": item.get("serverCount"),
    }


def list_spaces(client, space_id=None, name=None, state=None):
    if space_id is not None:
        item = client.query(BY_ID_QUERY, {"id": space_id}).get("networkSpaceById")
        items = [item] if item else []
    else:
        variables = {"pagination": {"filters": [eq_filter("name", name)]}} if name else None
        items = client.paginate(LIST_QUERY, "networkSpacesPaginated", variables, sort_by="id")
    results = [to_result(item) for item in items]
    if name is not None:
        results = [item for item in results if item["name"] == name]
    if state is not None:
        results = [item for item in results if item["state"] == state]
    return sorted(results, key=lambda item: item["id"] or 0)


def main():
    module = OmniDDIModule(
        argument_spec=dict(
            id=dict(type="int"),
            name=dict(type="str"),
            state=dict(type="str", choices=["PROVISIONING", "ACTIVE", "INACTIVE", "DELETING"]),
        ),
    )
    params = module.params
    spaces = module.run(lambda: list_spaces(module.client, params["id"], params["name"], params["state"]))
    module.exit(changed=False, network_spaces=spaces)


if __name__ == "__main__":
    main()
