#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

DOCUMENTATION = r"""
module: dns_zone
short_description: Manage OmniDDI DNS zones
version_added: 3.3.0
description:
  - Creates, updates and deletes a DNS zone in a DNS view.
  - The zone is found by O(view) (or O(view_id)) and O(name), by O(view) and O(cidr) for a Reverse zone without a
    name, or by O(id).
  - Only the options you set are compared and changed; omitted options keep their value in OmniDDI.
  - O(view), O(name), O(zone_type), O(network_scope), O(protocol) and O(cidr) cannot change on an existing zone; the
    module fails instead of replacing the zone.
options:
  state:
    description: V(present) creates or updates the zone, V(absent) deletes it.
    type: str
    choices: [present, absent]
    default: present
  id:
    description: Id of an existing zone.
    type: int
  view:
    description: Name of the DNS view (exact, case-sensitive).
    type: str
  view_id:
    description: Id of the DNS view, instead of O(view).
    type: int
  name:
    description:
      - Zone name, for example C(corp.example.com). Case and a trailing dot are ignored when comparing.
      - Required unless O(zone_type=Reverse) with O(protocol) and O(cidr), from which OmniDDI derives the name.
    type: str
  zone_type:
    description: Zone type. Defaults to V(Primary) when the zone is created.
    type: str
    choices: [Primary, Secondary, Forward, Reverse]
  network_scope:
    description: Network scope. Defaults to V(Internal) when the zone is created.
    type: str
    choices: [Internal, External]
  protocol:
    description: Address family of a Reverse zone. Requires O(cidr).
    type: str
    choices: [IPv4, IPv6]
  cidr:
    description:
      - Prefix of a Reverse zone, for example C(192.0.2.0/24). IPv4 needs /8, /16, /24 or /32; IPv6 a multiple of 4.
      - Compared as a network, so host bits are ignored.
    type: str
  ttl:
    description: Default TTL in seconds, between 1 and 2147483647.
    type: int
  refresh:
    description: SOA refresh in seconds, at least 300.
    type: int
  retry:
    description: SOA retry in seconds.
    type: int
  expiry:
    description: SOA expiry in seconds.
    type: int
  minimum:
    description: SOA minimum (negative caching) TTL in seconds.
    type: int
  email:
    description: SOA contact email.
    type: str
  primary_name_server:
    description: IP address of the SOA primary name server.
    type: str
  primary_servers:
    description: Primary servers of a Secondary zone, in order. Required when creating a Secondary zone.
    type: list
    elements: dict
    suboptions:
      ip:
        description: Server IP address.
        type: str
        required: true
      port:
        description: Server port.
        type: int
        default: 53
      tsig_key_id:
        description: TSIG key that secures transfers from this server.
        type: int
  nameservers:
    description: Forwarders (IP addresses) of a Forward zone. Required when creating a Forward zone.
    type: list
    elements: str
  policy:
    description: Forwarding policy of a Forward zone.
    type: str
  enable_dynamic_dns:
    description: Accept dynamic DNS updates.
    type: bool
  enable_dnssec:
    description: Sign the zone with DNSSEC.
    type: bool
  auto_create_ptr_records:
    description: Create PTR records for A and AAAA records automatically.
    type: bool
  enable_zone_transfer:
    description: Allow zone transfers.
    type: bool
  secure_sync:
    description: Secure the transfers from the primary servers.
    type: bool
  zone_acl_id:
    description:
      - ACL applied to the zone. OmniDDI does not return it, so it is only sent when the zone is created.
    type: int
  zone_transfer_tsig_key_id:
    description: TSIG key for zone transfers.
    type: int
  dynamic_dns_tsig_key_id:
    description: TSIG key for dynamic DNS updates.
    type: int
  secondary_sync_tsig_key_id:
    description: TSIG key for secondary synchronisation.
    type: int
  business_unit_ids:
    description: Business units that own the zone; the first is the primary one. Order of the others is ignored.
    type: list
    elements: int
  force:
    description:
      - Delete the zone even when it holds records that were not created automatically.
      - Without it, O(state=absent) fails while such records exist.
    type: bool
    default: false
extends_documentation_fragment:
  - akamai_ddi.omniddi.connection
  - akamai_ddi.omniddi.connection.APPROVAL
  - akamai_ddi.omniddi.connection.TAGS
attributes:
  check_mode:
    description: Reports the changes it would make without making them.
    support: full
  diff_mode:
    description: Returns the zone before and after the change.
    support: full
author:
  - Akamai-DDI OmniDDI Team (@Akamai-DDI)
"""

EXAMPLES = r"""
- name: Primary zone
  akamai_ddi.omniddi.dns_zone:
    view: internal
    name: corp.example.com
    ttl: 3600
    email: hostmaster@corp.example.com
    tags:
      Environment: prod

- name: Reverse zone named after its prefix
  akamai_ddi.omniddi.dns_zone:
    view: internal
    zone_type: Reverse
    protocol: IPv4
    cidr: 192.0.2.0/24

- name: Forward zone
  akamai_ddi.omniddi.dns_zone:
    view: internal
    name: partner.example.net
    zone_type: Forward
    nameservers: [198.51.100.53]

- name: Delete a zone and its records
  akamai_ddi.omniddi.dns_zone:
    view: internal
    name: old.example.com
    state: absent
    force: true
"""

RETURN = r"""
id:
  description: Id of the zone.
  returned: when state is present
  type: int
zone:
  description: The zone after the change; empty when it is absent.
  returned: always
  type: dict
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

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.common import (
    APPROVAL_ARGS,
    STATE_ARGS,
    TAG_ARGS,
    OmniDDIModule,
)
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.dns_zone_flow import ZoneFlow

ARGS = dict(
    id=dict(type="int"),
    view=dict(type="str"),
    view_id=dict(type="int"),
    name=dict(type="str"),
    zone_type=dict(type="str", choices=["Primary", "Secondary", "Forward", "Reverse"]),
    network_scope=dict(type="str", choices=["Internal", "External"]),
    protocol=dict(type="str", choices=["IPv4", "IPv6"]),
    cidr=dict(type="str"),
    ttl=dict(type="int"),
    refresh=dict(type="int"),
    retry=dict(type="int"),
    expiry=dict(type="int"),
    minimum=dict(type="int"),
    email=dict(type="str"),
    primary_name_server=dict(type="str"),
    primary_servers=dict(type="list", elements="dict", options=dict(
        ip=dict(type="str", required=True), port=dict(type="int", default=53), tsig_key_id=dict(type="int", no_log=False))),
    nameservers=dict(type="list", elements="str"),
    policy=dict(type="str"),
    enable_dynamic_dns=dict(type="bool"),
    enable_dnssec=dict(type="bool"),
    auto_create_ptr_records=dict(type="bool"),
    enable_zone_transfer=dict(type="bool"),
    secure_sync=dict(type="bool"),
    zone_acl_id=dict(type="int"),
    zone_transfer_tsig_key_id=dict(type="int", no_log=False),
    dynamic_dns_tsig_key_id=dict(type="int", no_log=False),
    secondary_sync_tsig_key_id=dict(type="int", no_log=False),
    business_unit_ids=dict(type="list", elements="int"),
    force=dict(type="bool", default=False),
)
ARGS.update(STATE_ARGS)
ARGS.update(APPROVAL_ARGS)
ARGS.update(TAG_ARGS)


def main():
    module = OmniDDIModule(
        argument_spec=ARGS,
        mutually_exclusive=[("view", "view_id")],
        required_one_of=[("id", "view", "view_id")],
    )
    result = module.run(lambda: ZoneFlow(module).run())
    module.exit(**result)


if __name__ == "__main__":
    main()
