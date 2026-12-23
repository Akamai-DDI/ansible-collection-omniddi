# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

DOCUMENTATION = r"""
name: next_free_subnet
short_description: Find the next free networks in an OmniDDI container
version_added: 3.3.0
description:
  - Returns free networks of a given prefix length inside an IPAM container without reserving them.
  - The networks returned by one call are always distinct and never overlap. To keep one, create it with
    M(akamai_ddi.omniddi.ipam_subnet) in the same play.
options:
  _terms:
    description: Container CIDRs, such as C(10.0.0.0/16), or container ids. One result list is returned per term.
    type: list
    elements: str
    required: true
  prefix_length:
    description: Prefix length of the networks to find, for example V(24).
    type: int
    required: true
  count:
    description: How many free networks to return per container.
    type: int
    default: 1
extends_documentation_fragment:
  - akamai_ddi.omniddi.plugin_connection
author:
  - Akamai-DDI OmniDDI Team (@Akamai-DDI)
"""

EXAMPLES = r"""
- name: Find a free /26 for a new application tier
  ansible.builtin.set_fact:
    app_cidr: "{{ lookup('akamai_ddi.omniddi.next_free_subnet', '10.0.0.0/16', prefix_length=26) }}"
"""

RETURN = r"""
_raw:
  description: Free networks in CIDR form, C(count) per term.
  type: list
  elements: str
"""

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import OmniDDIError
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.ipam import next_free_subnets
from ansible_collections.akamai_ddi.omniddi.plugins.plugin_utils.connection import client_from_options, raise_ansible


class LookupModule(LookupBase):
    def run(self, terms, variables=None, **kwargs):
        self.set_options(var_options=variables, direct=kwargs)
        count = self.get_option("count")
        if count < 1:
            raise AnsibleError("count must be at least 1")
        client = client_from_options(self.get_option)
        results = []
        try:
            for term in terms:
                found = next_free_subnets(client, str(term).strip(), self.get_option("prefix_length"),
                                          count=count, exclude=list(results))
                if len(found) < count:
                    raise AnsibleError("%s has fewer than %d free /%d networks" % (
                        term, count, self.get_option("prefix_length")))
                results.extend(found)
        except OmniDDIError as err:
            raise_ansible(err)
        return results
