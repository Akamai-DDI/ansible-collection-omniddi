# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0
"""Argument specs, normalisation helpers and the module wrapper every OmniDDI module uses."""

from __future__ import annotations

import ipaddress
import os
import re

from ansible.module_utils.basic import AnsibleModule, env_fallback
from ansible.module_utils.parsing.convert_bool import boolean

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.client import Client
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import ConfigError, OmniDDIError, user_message
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.lifecycle import Lifecycle
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.transport import (
    DEFAULT_MAX_RETRIES,
    DEFAULT_TIMEOUT,
    Config,
)

CONNECTION_ARGS = dict(
    endpoint=dict(type="str", fallback=(env_fallback, ["OMNIDDI_ENDPOINT"])),
    username=dict(type="str", fallback=(env_fallback, ["OMNIDDI_USERNAME"])),
    password=dict(type="str", no_log=True, fallback=(env_fallback, ["OMNIDDI_PASSWORD"])),
    network_space_id=dict(type="int", fallback=(env_fallback, ["OMNIDDI_NETWORK_SPACE_ID"])),
    validate_certs=dict(type="bool"),
    ca_cert_pem=dict(type="str", fallback=(env_fallback, ["OMNIDDI_CA_CERT_PEM"])),
    client_cert_pem=dict(type="str", fallback=(env_fallback, ["OMNIDDI_CLIENT_CERT_PEM"])),
    client_key_pem=dict(type="str", no_log=True, fallback=(env_fallback, ["OMNIDDI_CLIENT_KEY_PEM"])),
    proxy_url=dict(type="str", no_log=True, fallback=(env_fallback, ["OMNIDDI_PROXY_URL"])),
    max_retries=dict(type="int", fallback=(env_fallback, ["OMNIDDI_MAX_RETRIES"])),
    timeout=dict(type="int", fallback=(env_fallback, ["OMNIDDI_TIMEOUT"])),
    session_cache=dict(type="bool", fallback=(env_fallback, ["OMNIDDI_SESSION_CACHE"])),
)

APPROVAL_ARGS = dict(
    approval_mode=dict(type="str", choices=["fail", "wait"], fallback=(env_fallback, ["OMNIDDI_APPROVAL_MODE"])),
)

TAG_ARGS = dict(
    tags=dict(type="dict"),
    tags_list=dict(type="dict"),
    purge_tags=dict(type="bool", default=True),
)

STATE_ARGS = dict(state=dict(type="str", default="present", choices=["present", "absent"]))


def _env_bool(name, default):
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    try:
        return boolean(value, strict=True)
    except TypeError:
        return default


def config_from_params(params, user_agent_suffix=""):
    validate_certs = params.get("validate_certs")
    if validate_certs is None:
        validate_certs = not _env_bool("OMNIDDI_INSECURE", False)
    session_cache = params.get("session_cache")
    return Config(
        endpoint=params.get("endpoint"),
        username=params.get("username"),
        password=params.get("password"),
        network_space_id=params.get("network_space_id"),
        ca_cert_pem=params.get("ca_cert_pem"),
        client_cert_pem=params.get("client_cert_pem"),
        client_key_pem=params.get("client_key_pem"),
        proxy_url=params.get("proxy_url"),
        validate_certs=validate_certs,
        max_retries=DEFAULT_MAX_RETRIES if params.get("max_retries") is None else params["max_retries"],
        timeout=DEFAULT_TIMEOUT if params.get("timeout") is None else params["timeout"],
        session_cache=True if session_cache is None else session_cache,
        user_agent_suffix=user_agent_suffix,
    )


def normalize_fqdn(value):
    if value is None:
        return None
    text = str(value).strip().lower()
    return text if text == "." else text.rstrip(".")


def normalize_hostname(value):
    return None if value is None else str(value).strip().lower()


def canonical_ip(value):
    if value in (None, ""):
        return value
    try:
        return str(ipaddress.ip_address(str(value).strip()))
    except ValueError:
        return str(value).strip()


def canonical_cidr(value, strict=False):
    """Returns the network form of a CIDR (host bits cleared unless strict refuses them)."""
    if value in (None, ""):
        return value
    return str(ipaddress.ip_network(str(value).strip(), strict=strict))


def canonical_mac(value):
    if value in (None, ""):
        return value
    text = str(value).strip().lower().replace("-", ":")
    if re.match(r"^[0-9a-f]{12}$", text):
        text = ":".join(text[i:i + 2] for i in range(0, 12, 2))
    return text


def changed_fields(current, desired, normalizers=None):
    """Returns the desired keys (non-None) whose normalised value differs from current."""
    normalizers = normalizers or {}
    changes = {}
    for key, value in desired.items():
        if value is None:
            continue
        normalize = normalizers.get(key, lambda item: item)
        if normalize(value) != normalize((current or {}).get(key)):
            changes[key] = value
    return changes


class OmniDDIModule:
    """Wraps AnsibleModule with connection handling, warnings and OmniDDI-aware failures."""

    def __init__(self, argument_spec, supports_check_mode=True, **kwargs):
        clashes = sorted(set(argument_spec) & set(CONNECTION_ARGS))
        if clashes:
            raise ValueError("module options shadow connection options: %s" % ", ".join(clashes))
        spec = dict(CONNECTION_ARGS, **argument_spec)
        self.module = AnsibleModule(argument_spec=spec, supports_check_mode=supports_check_mode, **kwargs)
        self.params = self.module.params
        self.check_mode = self.module.check_mode
        self.warnings = []
        self._client = None

    @property
    def client(self):
        if self._client is None:
            for name in ("endpoint", "username", "password"):
                if not self.params.get(name):
                    self.fail("%s is required; set it as a module option or the OMNIDDI_%s environment variable" % (
                        name, name.upper()))
            ansible_version = getattr(self.module, "ansible_version", "")
            config = config_from_params(self.params, "ansible/%s" % ansible_version if ansible_version else "")
            if not config.validate_certs:
                self.warn("TLS certificate verification is disabled (validate_certs=false); use it only for "
                          "test systems.")
            try:
                self._client = Client(config)
            except ConfigError as err:
                self.fail(str(err))
        return self._client

    def lifecycle(self):
        mode = self.params.get("approval_mode") or "fail"
        return Lifecycle(self.client, mode, warn=self.warn)

    def warn(self, message):
        if message not in self.warnings:
            self.warnings.append(message)

    def fail(self, message, **result):
        for warning in self.warnings:
            self.module.warn(warning)
        self.module.fail_json(msg=message, **result)

    def exit(self, changed=False, diff=None, **result):
        for warning in self.warnings:
            self.module.warn(warning)
        if diff is not None and self.module._diff:
            result["diff"] = diff
        self.module.exit_json(changed=changed, **result)

    def accepted_writes(self):
        return list(self._client.accepted_writes) if self._client is not None else []

    def run(self, operation):
        """Runs operation() and turns OmniDDI errors into a readable task failure."""
        try:
            return operation()
        except OmniDDIError as err:
            accepted = self.accepted_writes()
            if accepted:
                self.fail("%s\n\nOmniDDI accepted %d change(s) before this error, so the task reports changed; "
                          "check the object in OmniDDI before running again." % (user_message(err), len(accepted)),
                          error_type=type(err).__name__, changed=True, accepted_writes=accepted)
            self.fail(user_message(err), error_type=type(err).__name__)
        return None
