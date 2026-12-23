# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0
"""Builds an OmniDDI client from a lookup or inventory plugin's options."""

from __future__ import annotations

from ansible.errors import AnsibleError
from ansible.release import __version__ as ansible_version
from ansible.utils.display import Display

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.client import Client
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.common import config_from_params
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import OmniDDIError, user_message

OPTION_NAMES = ("endpoint", "username", "password", "network_space_id", "validate_certs", "ca_cert_pem",
                "client_cert_pem", "client_key_pem", "proxy_url", "max_retries", "timeout", "session_cache")


def client_from_options(get_option):
    params = {name: get_option(name) for name in OPTION_NAMES}
    for name in ("endpoint", "username", "password"):
        if not params.get(name):
            raise AnsibleError("%s is required; set the option or the OMNIDDI_%s environment variable" % (
                name, name.upper()))
    try:
        config = config_from_params(params, "ansible/%s" % ansible_version)
        client = Client(config)
    except OmniDDIError as err:
        raise AnsibleError(user_message(err))
    if not config.validate_certs:
        Display().warning("TLS certificate verification is off for %s; use it only in a lab" % config.endpoint)
    return client


def raise_ansible(err):
    raise AnsibleError(user_message(err)) from err
