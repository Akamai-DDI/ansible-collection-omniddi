#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

DOCUMENTATION = r"""
module: dns_view_info
short_description: List OmniDDI DNS views
version_added: 3.3.0
description:
  - Returns OmniDDI DNS views, optionally narrowed by id, name or tag values.
options:
  id:
    description: Return only the view with this id.
    type: int
  name:
    description: Return only the view with exactly this name (case-sensitive).
    type: str
  tags:
    description:
      - Return only views whose tag (the key) holds the given value, compared case-insensitively. All pairs must
        match.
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
- name: Find the internal view
  akamai_ddi.omniddi.dns_view_info:
    name: internal
  register: views

- name: Use its id
  ansible.builtin.debug:
    msg: "{{ views.views[0].id }}"
"""

RETURN = r"""
views:
  description: The matching views, sorted by id.
  returned: always
  type: list
  elements: dict
  contains:
    id: {description: "View id.", type: int}
    name: {description: "View name.", type: str}
    description: {description: "Free-text description.", type: str}
    priority: {description: "Match priority.", type: int}
    zone_count: {description: "Number of zones.", type: int}
    server_group_ids: {description: "Server groups serving the view.", type: list, elements: int}
    recursion: {description: "Whether recursion is on.", type: bool}
    forward_only: {description: "Whether the view only forwards.", type: bool}
    match_recursive_only: {description: "Whether the view matches recursive queries only.", type: bool}
    forwarders: {description: "Forwarders (ip, port).", type: list, elements: dict}
    allow_recursion_acl_id: {description: "ACL allowed to recurse.", type: int}
    match_destinations_acl_id: {description: "ACL of matched destinations.", type: int}
    allow_query_acl_id: {description: "ACL allowed to query.", type: int}
    allow_update_acl_id: {description: "ACL allowed to update.", type: int}
    view_acl_id: {description: "ACL that selects the view.", type: int}
    max_cache_ttl: {description: "Maximum cache TTL.", type: int}
    max_ncache_ttl: {description: "Maximum negative cache TTL.", type: int}
    created_on: {description: "Creation time.", type: str}
    updated_on: {description: "Last update time.", type: str}
    tags: {description: "Tag values by tag name; null without the read_tags permission.", type: dict}
"""

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.common import OmniDDIModule
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.dns import list_views, tag_filters


def main():
    module = OmniDDIModule(
        argument_spec=dict(
            id=dict(type="int"),
            name=dict(type="str"),
            tags=dict(type="dict"),
        ),
    )
    params = module.params
    views = module.run(lambda: list_views(module.client, params["id"], params["name"], tag_filters(params["tags"])))
    module.exit(changed=False, views=views)


if __name__ == "__main__":
    main()
