# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

DOCUMENTATION = r"""
name: omniddi
short_description: Build an inventory from OmniDDI DNS records and DHCP host reservations
version_added: 3.3.0
description:
  - Adds a host for every OmniDDI DNS A/AAAA record and/or DHCP host reservation that matches the tag filters.
  - Each host gets C(ansible_host) set to its IP address and its OmniDDI tags in C(omniddi_tags), so
    O(keyed_groups) and O(groups) can group hosts by tag.
  - The configuration file name must end in C(omniddi.yml) or C(omniddi.yaml).
extends_documentation_fragment:
  - akamai_ddi.omniddi.plugin_connection
  - constructed
options:
  plugin:
    description: Marks this file as a configuration for this plugin.
    type: str
    required: true
    choices: [akamai_ddi.omniddi.omniddi]
  sources:
    description: Which OmniDDI objects become hosts.
    type: list
    elements: str
    choices: [dns_records, host_reservations]
    default: [dns_records]
  tags:
    description:
      - Only include objects whose tag has the given value, as a mapping of tag name to value.
      - Every listed tag must match. A list value matches any of its values.
    type: dict
    default: {}
  views:
    description: Only include DNS records from these DNS views.
    type: list
    elements: str
    default: []
  zones:
    description: Only include DNS records from these zones.
    type: list
    elements: str
    default: []
  record_types:
    description: DNS record types that become hosts.
    type: list
    elements: str
    default: [A, AAAA]
  subnets:
    description: Only include host reservations from these subnets, in CIDR form.
    type: list
    elements: str
    default: []
  hostname:
    description:
      - What to name each host.
      - V(name) uses the record's FQDN or the reservation's name. V(ip) uses the IP address.
    type: str
    choices: [name, ip]
    default: name
author:
  - Akamai-DDI OmniDDI Team (@Akamai-DDI)
"""

EXAMPLES = r"""
# prod.omniddi.yml
plugin: akamai_ddi.omniddi.omniddi
sources: [dns_records, host_reservations]
tags:
  Environment: prod
keyed_groups:
  - key: omniddi_tags.Application
    prefix: app
groups:
  web: "'web' in omniddi_tags.get('Role', '')"
"""

from ansible.plugins.inventory import BaseInventoryPlugin, Constructable

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.dhcp import list_host_reservations
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.dns import list_records
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import OmniDDIError
from ansible_collections.akamai_ddi.omniddi.plugins.plugin_utils.connection import client_from_options, raise_ansible


def tag_filters(tags):
    filters = []
    for name, value in sorted((tags or {}).items()):
        field = "tag.%s" % name
        if isinstance(value, list):
            filters.append({"field": field, "operator": "IN", "values": [str(item) for item in value]})
        else:
            filters.append({"field": field, "operator": "EQ", "value": str(value)})
    return filters


def tags_match(object_tags, wanted):
    for name, value in (wanted or {}).items():
        held = object_tags.get(name)
        held_values = held if isinstance(held, list) else ([] if held is None else [held])
        wanted_values = value if isinstance(value, list) else [value]
        if not set(str(item) for item in held_values) & set(str(item) for item in wanted_values):
            return False
    return True


def all_tags(obj):
    """Single-value and multi-value tags in one dict, or None when the object carries no tag data."""
    if obj.get("tags") is None and obj.get("tags_list") is None:
        return None
    return dict(obj.get("tags") or {}, **(obj.get("tags_list") or {}))


def record_hosts(client, options):
    hosts = []
    zones = options["zones"] or [None]
    views = options["views"] or [None]
    for view in views:
        for zone in zones:
            records = list_records(client, view=view, zone=zone, record_types=options["record_types"],
                                   tag_filters=tag_filters(options["tags"]))
            for record in records:
                if record.get("enabled") is False:
                    continue
                disabled = set(record.get("disabled_values") or [])
                for address in [value for value in record.get("values") or [] if value not in disabled]:
                    hosts.append({"name": record.get("fqdn") or record.get("name"), "ip": address,
                                  "source": "dns_record", "object": record})
    return hosts


def reservation_hosts(client, options):
    hosts = []
    for subnet in options["subnets"] or [None]:
        for reservation in list_host_reservations(client, subnet=subnet, tag_filters=tag_filters(options["tags"])):
            hosts.append({"name": reservation.get("name"), "ip": reservation.get("ip_address"),
                          "source": "host_reservation", "object": reservation})
    return hosts


class InventoryModule(BaseInventoryPlugin, Constructable):
    NAME = "akamai_ddi.omniddi.omniddi"

    def verify_file(self, path):
        return super().verify_file(path) and path.endswith(("omniddi.yml", "omniddi.yaml"))

    def parse(self, inventory, loader, path, cache=True):
        super().parse(inventory, loader, path, cache)
        self._read_config_data(path)
        options = {name: self.get_option(name) for name in
                   ("sources", "tags", "views", "zones", "record_types", "subnets", "hostname")}
        client = client_from_options(self.get_option)
        try:
            found = []
            if "dns_records" in options["sources"]:
                found.extend(record_hosts(client, options))
            if "host_reservations" in options["sources"]:
                found.extend(reservation_hosts(client, options))
        except OmniDDIError as err:
            raise_ansible(err)
        seen = set()
        for host in found:
            object_tags = all_tags(host["object"])
            if host["ip"] and (object_tags is None or tags_match(object_tags, options["tags"])):
                self._add_host(host, options["hostname"], seen)

    def _add_host(self, host, hostname_mode, seen):
        name = host["ip"] if hostname_mode == "ip" or not host["name"] else host["name"]
        if name in seen:
            return
        seen.add(name)
        obj = host["object"]
        self.inventory.add_host(name)
        host_vars = {
            "ansible_host": host["ip"],
            "omniddi_source": host["source"],
            "omniddi_id": obj.get("id"),
            "omniddi_tags": all_tags(obj) or {},
            "omniddi_object": obj,
        }
        for key, value in host_vars.items():
            self.inventory.set_variable(name, key, value)
        strict = self.get_option("strict")
        self._set_composite_vars(self.get_option("compose"), host_vars, name, strict=strict)
        self._add_host_to_composed_groups(self.get_option("groups"), host_vars, name, strict=strict)
        self._add_host_to_keyed_groups(self.get_option("keyed_groups"), host_vars, name, strict=strict)
