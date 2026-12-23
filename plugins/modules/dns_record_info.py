#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

DOCUMENTATION = r"""
module: dns_record_info
short_description: List OmniDDI DNS record sets
version_added: 3.3.0
description:
  - Returns active OmniDDI DNS record sets, optionally narrowed by view, zone, type, owner name or tag values.
  - Filters are applied by OmniDDI, so large zones are not downloaded whole.
options:
  id:
    description: Return only the record set with this id.
    type: int
  view:
    description: Return only record sets in the view with exactly this name.
    type: str
  zone:
    description: Return only record sets in zones with this name; case and a trailing dot are ignored.
    type: str
  zone_id:
    description: Return only record sets in the zone with this id.
    type: int
  type:
    description: Return only record sets of these types, for example V(A) or V(CNAME). Case-insensitive.
    type: list
    elements: str
  name:
    description: Return only record sets with this owner name relative to the zone (V(@) for the apex).
    type: str
  tags:
    description:
      - Return only record sets whose tag (the key) holds the given value, compared case-insensitively. All pairs
        must match.
      - An unknown tag name makes the task fail.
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
- name: Production A records of one zone
  akamai_ddi.omniddi.dns_record_info:
    view: internal
    zone: corp.example.com
    type: [A, AAAA]
    tags:
      Environment: prod
  register: found

- name: Show their names
  ansible.builtin.debug:
    msg: "{{ found.records | map(attribute='fqdn') | list }}"
"""

RETURN = r"""
records:
  description: The matching record sets, sorted by id.
  returned: always
  type: list
  elements: dict
  contains:
    id: {description: "Record set id.", type: int}
    zone_id: {description: "Zone id.", type: int}
    zone: {description: "Zone name.", type: str}
    view_id: {description: "View id.", type: int}
    view: {description: "View name.", type: str}
    name: {description: "Owner name relative to the zone; V(@) is the apex.", type: str}
    fqdn: {description: "Fully qualified owner name without trailing dot.", type: str}
    type: {description: "Record type.", type: str}
    ttl: {description: "TTL, or the zone TTL when the record has none.", type: int}
    effective_ttl: {description: "TTL that DNS answers use.", type: int}
    rdata: {description: "Values in presentation form (JSON text for structured types).", type: list, elements: str}
    disabled_values: {description: "Values left out of the live answer.", type: list, elements: str}
    mx: {description: "MX values.", type: list, elements: dict, returned: for MX records}
    srv: {description: "SRV values.", type: list, elements: dict, returned: for SRV records}
    caa: {description: "CAA values.", type: list, elements: dict, returned: for CAA records}
    data: {description: "Record data as OmniDDI stores it.", type: raw}
    active: {description: "Whether the record set is active.", type: bool}
    enabled: {description: "Whether the record set is active and has an enabled value.", type: bool}
    is_auto_created: {description: "Whether a zone sync created the record set.", type: bool}
    record_set_ordering: {description: "Answer ordering.", type: str}
    created_on: {description: "Creation time.", type: str}
    updated_on: {description: "Last update time.", type: str}
    tags: {description: "Tag values by tag name; null without the read_tags permission.", type: dict}
"""

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.common import OmniDDIModule
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.dns import (
    find_records,
    record_by_id,
    record_to_result,
    tag_filters,
)


def find(client, params):
    if params["id"] is not None:
        dto = record_by_id(client, params["id"])
        return [record_to_result(dto)] if dto else []
    return find_records(client, view=params["view"], zone=params["zone"], record_types=params["type"],
                        name=params["name"], tag_filters=tag_filters(params["tags"]), zone_id=params["zone_id"])


def main():
    module = OmniDDIModule(
        argument_spec=dict(
            id=dict(type="int"),
            view=dict(type="str"),
            zone=dict(type="str"),
            zone_id=dict(type="int"),
            type=dict(type="list", elements="str"),
            name=dict(type="str"),
            tags=dict(type="dict"),
        ),
        mutually_exclusive=[("zone", "zone_id"), ("id", "view"), ("id", "zone"), ("id", "zone_id")],
    )
    records = module.run(lambda: find(module.client, module.params))
    module.exit(changed=False, records=records)


if __name__ == "__main__":
    main()
