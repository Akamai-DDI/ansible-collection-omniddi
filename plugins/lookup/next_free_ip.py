# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

DOCUMENTATION = r"""
name: next_free_ip
short_description: Find the next free IP addresses in an OmniDDI subnet
version_added: 3.3.0
description:
  - Returns free IP addresses from an IPAM subnet without reserving them.
  - The addresses returned by one call are always distinct. To keep an address, create it with
    M(akamai_ddi.omniddi.ipam_address) or M(akamai_ddi.omniddi.dhcp_host_reservation) in the same play.
options:
  _terms:
    description: Subnet CIDRs, such as C(10.20.0.0/24), or subnet ids. One result list is returned per term.
    type: list
    elements: str
    required: true
  count:
    description: How many free addresses to return per subnet.
    type: int
    default: 1
  exclude:
    description: Addresses to skip, for example ones already handed out earlier in the play.
    type: list
    elements: str
    default: []
extends_documentation_fragment:
  - akamai_ddi.omniddi.plugin_connection
author:
  - Akamai-DDI OmniDDI Team (@Akamai-DDI)
"""

EXAMPLES = r"""
- name: Pick one address for a new web server
  ansible.builtin.set_fact:
    web_ip: "{{ lookup('akamai_ddi.omniddi.next_free_ip', '10.20.0.0/24') }}"

- name: Pick three distinct addresses
  ansible.builtin.set_fact:
    pool: "{{ lookup('akamai_ddi.omniddi.next_free_ip', '10.20.0.0/24', count=3, wantlist=True) }}"
"""

RETURN = r"""
_raw:
  description: Free IP addresses, C(count) per term, in ascending order.
  type: list
  elements: str
"""

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import OmniDDIError
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.ipam import next_free_ips
from ansible_collections.akamai_ddi.omniddi.plugins.plugin_utils.connection import client_from_options, raise_ansible


class LookupModule(LookupBase):
    def run(self, terms, variables=None, **kwargs):
        self.set_options(var_options=variables, direct=kwargs)
        count = self.get_option("count")
        if count < 1:
            raise AnsibleError("count must be at least 1")
        client = client_from_options(self.get_option)
        exclude = list(self.get_option("exclude") or [])
        results = []
        try:
            for term in terms:
                found = next_free_ips(client, str(term).strip(), count=count, exclude=exclude)
                if len(found) < count:
                    raise AnsibleError("%s has fewer than %d free addresses" % (term, count))
                exclude.extend(found)
                results.extend(found)
        except OmniDDIError as err:
            raise_ansible(err)
        return results
