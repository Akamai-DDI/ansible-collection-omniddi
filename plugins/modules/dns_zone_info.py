#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

DOCUMENTATION = r"""
module: dns_zone_info
short_description: List OmniDDI DNS zones
version_added: 3.3.0
description:
  - Returns OmniDDI DNS zones, optionally narrowed by id, view, name or tag values.
options:
  id:
    description: Return only the zone with this id.
    type: int
  view:
    description: Return only zones in the view with exactly this name.
    type: str
  view_id:
    description: Return only zones in the view with this id.
    type: int
  name:
    description: Return only zones with this name; case and a trailing dot are ignored.
    type: str
  tags:
    description:
      - Return only zones whose tag (the key) holds the given value, compared case-insensitively. All pairs must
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
- name: Production zones of the internal view
  akamai_ddi.omniddi.dns_zone_info:
    view: internal
    tags:
      Environment: prod
  register: zones
"""

RETURN = r"""
zones:
  description: The matching zones, sorted by id, in the form M(akamai_ddi.omniddi.dns_zone) returns.
  returned: always
  type: list
  elements: dict
  contains:
    id: {description: "Zone id.", type: int}
    name: {description: "Zone name as OmniDDI stores it.", type: str}
    view_id: {description: "View id.", type: int}
    view_name: {description: "View name.", type: str}
    zone_type: {description: "Zone type.", type: str}
    network_scope: {description: "Network scope.", type: str}
    protocol: {description: "Address family of a Reverse zone.", type: str}
    cidr: {description: "Prefix of a Reverse zone.", type: str}
    ttl: {description: "Default TTL.", type: int}
    refresh: {description: "SOA refresh.", type: int}
    retry: {description: "SOA retry.", type: int}
    expiry: {description: "SOA expiry.", type: int}
    minimum: {description: "SOA minimum TTL.", type: int}
    soa_serial: {description: "SOA serial.", type: int}
    email: {description: "SOA contact email.", type: str}
    primary_name_server: {description: "SOA primary name server.", type: str}
    primary_servers: {description: "Primary servers (ip, port, tsig_key_id) of a Secondary zone.", type: list, elements: dict}
    nameservers: {description: "Forwarders of a Forward zone.", type: list, elements: str}
    policy: {description: "Forwarding policy.", type: str}
    enable_dynamic_dns: {description: "Whether dynamic DNS is on.", type: bool}
    enable_dnssec: {description: "Whether DNSSEC is on.", type: bool}
    auto_create_ptr_records: {description: "Whether PTR records are created automatically.", type: bool}
    enable_zone_transfer: {description: "Whether zone transfers are allowed.", type: bool}
    secure_sync: {description: "Whether transfers from the primaries are secured.", type: bool}
    zone_transfer_tsig_key_id: {description: "TSIG key for zone transfers.", type: int}
    dynamic_dns_tsig_key_id: {description: "TSIG key for dynamic DNS.", type: int}
    secondary_sync_tsig_key_id: {description: "TSIG key for secondary synchronisation.", type: int}
    business_unit_ids: {description: "Owning business units, primary first.", type: list, elements: int}
    records_count: {description: "Number of records.", type: int}
    created_on: {description: "Creation time.", type: str}
    updated_on: {description: "Last update time.", type: str}
    tags: {description: "Tag values by tag name; null without the read_tags permission.", type: dict}
"""

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.common import OmniDDIModule
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.dns import list_zones, tag_filters


def main():
    module = OmniDDIModule(
        argument_spec=dict(
            id=dict(type="int"),
            view=dict(type="str"),
            view_id=dict(type="int"),
            name=dict(type="str"),
            tags=dict(type="dict"),
        ),
        mutually_exclusive=[("view", "view_id"), ("id", "view"), ("id", "view_id")],
    )
    params = module.params
    zones = module.run(lambda: list_zones(module.client, params["view"], params["view_id"], params["name"],
                                          params["id"], tag_filters(params["tags"])))
    module.exit(changed=False, zones=zones)


if __name__ == "__main__":
    main()
