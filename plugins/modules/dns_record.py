#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

DOCUMENTATION = r"""
module: dns_record
short_description: Manage OmniDDI DNS record sets
version_added: 3.3.0
description:
  - Creates, updates and deletes a DNS record set, that is every value of one owner name and type in a zone.
  - The record set is found by O(zone) (or O(zone_id)), O(name) and O(type), or by O(id).
  - Only the options you set are compared and changed; omitted options keep their value in OmniDDI.
  - A record set that a zone sync retired (inactive) is reactivated instead of created again.
options:
  state:
    description:
      - V(present) creates or updates the record set.
      - V(absent) deletes it. For A, AAAA, NS, PTR, SPF and TXT records, setting O(values) removes only those values
        and deletes the record set when none remain.
    type: str
    choices: [present, absent]
    default: present
  id:
    description:
      - Id of an existing record set. Needed to rename a record set.
    type: int
  view:
    description:
      - Name of the DNS view that holds O(zone). Needed when a zone of that name exists in several views.
    type: str
  zone:
    description:
      - Name of the zone, for example C(corp.example.com). Case and a trailing dot are ignored.
    type: str
  zone_id:
    description:
      - Id of the zone, instead of O(zone).
    type: int
  name:
    description:
      - Owner name relative to the zone, for example C(www). Use V(@) for the zone apex.
      - Compared case-insensitively. An absolute name inside the zone, such as C(www.corp.example.com.), is turned
        into the relative name.
    type: str
  type:
    description:
      - Record type, for example V(A), V(CNAME) or V(MX). Case-insensitive.
      - One of A, AAAA, AFSDB, ANAME, CAA, CNAME, DNAME, DNSKEY, DS, EUI48, EUI64, HINFO, HTTPS, ISDN, LOC, MB, MD,
        MF, MG, MR, MX, NAPTR, NS, PTR, PX, RP, RRSIG, RT, SOA, SPF, SRV, SSHFP, SVCB, TLSA, TXT, URI, X25.
    type: str
  ttl:
    description: Time to live in seconds, between 1 and 2147483647.
    type: int
  values:
    description:
      - Record values, in order. For A, AAAA, NS, PTR, SPF and TXT records; exactly one value for CNAME, DNAME,
        DNSKEY, EUI48, EUI64, LOC, MB, MD, MF, MG, MR, RRSIG, SOA and X25 records.
      - Host names are compared without case or trailing dot, IP addresses in canonical form.
    type: list
    elements: str
  disabled_values:
    description:
      - Values from O(values) that stay in OmniDDI but are left out of the live DNS answer. At least one value must
        stay enabled. For A, AAAA, NS, PTR, SPF and TXT records.
      - When not set, values already disabled in OmniDDI stay disabled.
    type: list
    elements: str
  mx:
    description: MX values.
    type: list
    elements: dict
    suboptions:
      preference:
        description: Preference, 0 to 65535.
        type: int
        required: true
      exchange:
        description: Mail exchanger host name.
        type: str
        required: true
  srv:
    description: SRV values.
    type: list
    elements: dict
    suboptions:
      priority:
        description: Priority, 0 to 65535.
        type: int
        required: true
      weight:
        description: Weight, 0 to 65535.
        type: int
        required: true
      port:
        description: Port, 0 to 65535.
        type: int
        required: true
      host:
        description: Target host name.
        type: str
        required: true
  caa:
    description: CAA values.
    type: list
    elements: dict
    suboptions:
      flag:
        description: Flag byte.
        type: int
        choices: [0, 128]
        default: 0
      tag:
        description: Property tag.
        type: str
        choices: [issue, issuewild, iodef]
        required: true
      value:
        description: Property value.
        type: str
        required: true
  data:
    description:
      - Record data as OmniDDI stores it, as a dict, a list or a JSON string. For MX, SRV, CAA and the types without
        another form (AFSDB, ANAME, DS, HINFO, HTTPS, ISDN, NAPTR, PX, RP, RT, SSHFP, SVCB, TLSA, URI).
      - Compared ignoring key order and number formatting.
    type: raw
    aliases: [data_json]
  record_set_ordering:
    description: Order in which the values are answered.
    type: str
    choices: [default, random, cyclic]
extends_documentation_fragment:
  - akamai_ddi.omniddi.connection
  - akamai_ddi.omniddi.connection.APPROVAL
  - akamai_ddi.omniddi.connection.TAGS
attributes:
  check_mode:
    description: Reports the changes it would make without making them.
    support: full
  diff_mode:
    description: Returns the record set before and after the change.
    support: full
author:
  - Akamai-DDI OmniDDI Team (@Akamai-DDI)
"""

EXAMPLES = r"""
- name: Web servers
  akamai_ddi.omniddi.dns_record:
    view: internal
    zone: corp.example.com
    name: www
    type: A
    ttl: 300
    values: [192.0.2.10, 192.0.2.11]
    tags:
      Environment: prod

- name: Mail exchangers at the apex
  akamai_ddi.omniddi.dns_record:
    view: internal
    zone: corp.example.com
    name: "@"
    type: MX
    mx:
      - {preference: 10, exchange: mx1.corp.example.com}
      - {preference: 20, exchange: mx2.corp.example.com}

- name: Take one web server out of the A record set
  akamai_ddi.omniddi.dns_record:
    view: internal
    zone: corp.example.com
    name: www
    type: A
    values: [192.0.2.11]
    state: absent
"""

RETURN = r"""
id:
  description: Id of the record set. Not returned when it was deleted or did not exist.
  returned: when state is present
  type: int
record:
  description: The record set after the change; empty when it is absent.
  returned: always
  type: dict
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

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.common import (
    APPROVAL_ARGS,
    STATE_ARGS,
    TAG_ARGS,
    OmniDDIModule,
)
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.dns_record_flow import RecordFlow

ARGS = dict(
    id=dict(type="int"),
    view=dict(type="str"),
    zone=dict(type="str"),
    zone_id=dict(type="int"),
    name=dict(type="str"),
    type=dict(type="str"),
    ttl=dict(type="int"),
    values=dict(type="list", elements="str"),
    disabled_values=dict(type="list", elements="str"),
    mx=dict(type="list", elements="dict", options=dict(
        preference=dict(type="int", required=True), exchange=dict(type="str", required=True))),
    srv=dict(type="list", elements="dict", options=dict(
        priority=dict(type="int", required=True), weight=dict(type="int", required=True),
        port=dict(type="int", required=True), host=dict(type="str", required=True))),
    caa=dict(type="list", elements="dict", options=dict(
        flag=dict(type="int", choices=[0, 128], default=0),
        tag=dict(type="str", required=True, choices=["issue", "issuewild", "iodef"]),
        value=dict(type="str", required=True))),
    data=dict(type="raw", aliases=["data_json"]),
    record_set_ordering=dict(type="str", choices=["default", "random", "cyclic"]),
)
ARGS.update(STATE_ARGS)
ARGS.update(APPROVAL_ARGS)
ARGS.update(TAG_ARGS)


def main():
    module = OmniDDIModule(
        argument_spec=ARGS,
        mutually_exclusive=[("zone", "zone_id"), ("id", "zone"), ("id", "zone_id"), ("id", "view")],
        required_one_of=[("id", "zone", "zone_id")],
        required_by={"view": "zone"},
    )
    result = module.run(lambda: RecordFlow(module).run())
    module.exit(**result)


if __name__ == "__main__":
    main()
