# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0
"""DNS zone parsing, validation, request bodies and comparison with what OmniDDI holds."""

from __future__ import annotations

import ipaddress
import json
import re

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.common import normalize_fqdn
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import ConfigError

ZONE_TYPES = ("Primary", "Secondary", "Forward", "Reverse")
NETWORK_SCOPES = ("Internal", "External")
PROTOCOLS = ("IPv4", "IPv6")
DEFAULT_DNS_PORT = 53
MAX_INT = 2147483647
DNS_LABEL = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
INT_RANGES = {"ttl": 1, "refresh": 300, "retry": 1, "expiry": 1, "minimum": 1}
SCALAR_FIELDS = ("ttl", "refresh", "retry", "expiry", "minimum", "email", "policy", "enable_dynamic_dns",
                 "enable_dnssec", "auto_create_ptr_records", "enable_zone_transfer", "secure_sync")
KEY_FIELDS = ("zone_transfer_tsig_key_id", "dynamic_dns_tsig_key_id", "secondary_sync_tsig_key_id")
REPLACE_FIELDS = ("zone_type", "network_scope", "protocol", "cidr")


def as_int(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    try:
        return int(float(str(value).strip()))
    except ValueError:
        return None


def as_bool(value):
    return value if isinstance(value, bool) else None


def as_str(value):
    return value if isinstance(value, str) and value != "" else None


def first(*values):
    for value in values:
        if value is not None:
            return value
    return None


def canonical_choice(value, choices):
    if value is None:
        return None
    text = str(value)
    member = text.rsplit(".", 1)[-1]
    for choice in choices:
        if choice.lower() in (text.lower(), member.lower()):
            return choice
    return text


def same_address(left, right):
    try:
        a, b = ipaddress.ip_address(str(left).strip()), ipaddress.ip_address(str(right).strip())
    except ValueError:
        return left == right
    a = a.ipv4_mapped or a if a.version == 6 else a
    b = b.ipv4_mapped or b if b.version == 6 else b
    return a == b


def same_cidr(left, right):
    try:
        a = ipaddress.ip_network(str(left).strip(), strict=False)
        b = ipaddress.ip_network(str(right).strip(), strict=False)
    except ValueError:
        return left == right
    return a == b


def _config(dto):
    config = dto.get("configJson")
    if isinstance(config, str):
        try:
            config = json.loads(config)
        except ValueError:
            config = None
    return config if isinstance(config, dict) else {}


def _feature(config, block, flat):
    value = config.get(block)
    if isinstance(value, dict) and isinstance(value.get("enable"), bool):
        return value["enable"]
    if isinstance(value, bool):
        return value
    return as_bool(config.get(flat)) or False


def _endpoint(raw):
    if isinstance(raw, str) and raw:
        return raw.strip(), DEFAULT_DNS_PORT, False
    if isinstance(raw, dict):
        address = as_str(raw.get("ip")) or as_str(raw.get("serverName"))
        if address is None:
            return None
        return address, first(as_int(raw.get("port")), DEFAULT_DNS_PORT), raw.get("secure_sync") is True
    return None


def _endpoints(raw):
    if not isinstance(raw, list):
        return None
    return [item for item in (_endpoint(entry) for entry in raw) if item is not None]


def _business_units(dto):
    primary = (dto.get("primaryBusinessUnit") or {}).get("id")
    ids = [primary] if primary is not None else []
    ids.extend(unit.get("id") for unit in dto.get("businessUnits") or [] if unit.get("id") != primary)
    return ids


def zone_to_result(dto):
    config = _config(dto)
    soa = dto.get("soa") or {}
    sync_key = dto.get("secondarySyncTsigKeyId")
    servers = _endpoints(config.get("primary_servers"))
    nameservers = _endpoints(config.get("nameservers"))
    secure_sync = as_bool(config.get("secure_sync"))
    if secure_sync is None and any(secure for _ip, _port, secure in servers or []):
        secure_sync = True
    return {
        "id": dto.get("id"),
        "name": dto.get("name"),
        "view_id": dto.get("viewId"),
        "view_name": dto.get("viewName"),
        "zone_type": canonical_choice(dto.get("zoneType"), ZONE_TYPES),
        "network_scope": canonical_choice(dto.get("networkScope"), NETWORK_SCOPES),
        "protocol": canonical_choice(as_str(config.get("protocol")), PROTOCOLS),
        "cidr": as_str(config.get("cidr")),
        "ttl": first(as_int(config.get("ttl")), as_int(soa.get("ttl"))),
        "refresh": first(as_int(config.get("refresh")), as_int(soa.get("refresh"))),
        "retry": first(as_int(config.get("retry")), as_int(soa.get("retry"))),
        "expiry": first(as_int(config.get("expiry")), as_int(soa.get("expire"))),
        "minimum": first(as_int(config.get("minimum")), as_int(soa.get("nttl"))),
        "soa_serial": as_int(soa.get("serial")),
        "email": as_str(config.get("email")),
        "primary_name_server": soa.get("primaryNameServer"),
        "policy": as_str(config.get("policy")),
        "enable_dynamic_dns": _feature(config, "dynamic_dns", "enable_dynamic_dns"),
        "enable_dnssec": _feature(config, "dnssec", "enable_dnssec"),
        "auto_create_ptr_records": as_bool(config.get("auto_create_ptr_records")),
        "enable_zone_transfer": _feature(config, "zone_transfer", "enable_zone_transfer"),
        "secure_sync": secure_sync,
        "primary_servers": None if servers is None else [
            {"ip": ip, "port": port, "tsig_key_id": sync_key if secure else None} for ip, port, secure in servers],
        "nameservers": None if nameservers is None else [ip for ip, _port, _secure in nameservers],
        "zone_transfer_tsig_key_id": dto.get("zoneTransferTsigKeyId"),
        "dynamic_dns_tsig_key_id": dto.get("dynamicDnsTsigKeyId"),
        "secondary_sync_tsig_key_id": sync_key,
        "business_unit_ids": _business_units(dto),
        "records_count": dto.get("recordsCount"),
        "created_on": dto.get("createdOn"),
        "updated_on": dto.get("updatedOn"),
        "tags": dto.get("tags"),
    }


def validate_zone_name(name):
    trimmed = str(name).strip()
    trimmed = trimmed[:-1] if trimmed.endswith(".") else trimmed
    if not trimmed or len(trimmed) > 253:
        raise ConfigError("zone name %r must be between 1 and 253 characters." % name)
    for label in trimmed.split("."):
        if not DNS_LABEL.match(label):
            raise ConfigError("zone name %r has the invalid label %r: each label must start and end with a letter or "
                              "digit and contain only letters, digits and hyphens." % (name, label))


def reverse_prefix(cidr):
    try:
        prefix = ipaddress.ip_network(str(cidr).strip(), strict=False)
    except ValueError:
        raise ConfigError("%r is not a valid CIDR." % cidr)
    if prefix.version == 4 and (prefix.prefixlen < 8 or prefix.prefixlen % 8):
        raise ConfigError("an IPv4 reverse zone needs a /8, /16, /24 or /32 prefix, got /%d." % prefix.prefixlen)
    if prefix.version == 6 and prefix.prefixlen % 4:
        raise ConfigError("an IPv6 reverse zone needs a prefix that is a multiple of 4, got /%d." % prefix.prefixlen)
    return prefix


def reverse_name(protocol, cidr):
    """The reverse zone name for a prefix, or None for an IPv4 /32 (which has no derived name)."""
    prefix = reverse_prefix(cidr)
    if str(protocol).lower() == "ipv4" and prefix.version == 4 and 8 <= prefix.prefixlen <= 24:
        octets = str(prefix.network_address).split(".")[:prefix.prefixlen // 8]
        return ".".join(list(reversed(octets)) + ["in-addr", "arpa"])
    if str(protocol).lower() == "ipv6" and prefix.version == 6:
        nibbles = prefix.network_address.exploded.replace(":", "")[:prefix.prefixlen // 4]
        return ".".join(list(reversed(nibbles)) + ["ip6", "arpa"])
    return None


def expected_name(params):
    if params.get("name"):
        return normalize_fqdn(params["name"])
    if params.get("protocol") and params.get("cidr"):
        return reverse_name(params["protocol"], params["cidr"])
    return None


def _check_ip(value, option):
    try:
        ipaddress.ip_address(str(value).strip())
    except ValueError:
        raise ConfigError("%s: %r is not a valid IPv4 or IPv6 address." % (option, value))


def _check_ranges(params):
    for field, low in INT_RANGES.items():
        value = params.get(field)
        if value is not None and not low <= value <= MAX_INT:
            raise ConfigError("%s must be between %d and %d." % (field, low, MAX_INT))
    for field in KEY_FIELDS + ("zone_acl_id",):
        if params.get(field) is not None and params[field] < 1:
            raise ConfigError("%s must be a positive integer." % field)
    units = params.get("business_unit_ids")
    if units is not None and (not units or any(unit < 1 for unit in units)):
        raise ConfigError("business_unit_ids must list at least one positive id.")


def _check_servers(params):
    if params.get("primary_name_server"):
        _check_ip(params["primary_name_server"], "primary_name_server")
    for address in params.get("nameservers") or []:
        _check_ip(address, "nameservers")
    seen = set()
    for server in params.get("primary_servers") or []:
        _check_ip(server["ip"], "primary_servers")
        if not 1 <= server["port"] <= 65535:
            raise ConfigError("primary_servers: port must be between 1 and 65535.")
        if server.get("tsig_key_id") is not None and server["tsig_key_id"] < 1:
            raise ConfigError("primary_servers: tsig_key_id must be a positive integer.")
        key = (_unmapped(server["ip"]), server["port"])
        if key in seen:
            raise ConfigError("Primary server %s appears more than once." % server["ip"])
        seen.add(key)


def _unmapped(value):
    address = ipaddress.ip_address(str(value).strip())
    return str(address.ipv4_mapped or address) if address.version == 6 else str(address)


def validate_zone(params, zone_type, creating=True):
    """Checks option values and the zone_type-dependent shape; zone_type is the effective type."""
    if params.get("name"):
        validate_zone_name(params["name"])
    has_cidr, has_protocol = params.get("cidr") is not None, params.get("protocol") is not None
    if creating and not params.get("name") and not (zone_type == "Reverse" and has_cidr and has_protocol):
        raise ConfigError("name is required, except for a Reverse zone that sets protocol and cidr.")
    if zone_type != "Reverse" and (has_cidr or has_protocol):
        raise ConfigError("protocol and cidr only apply to a Reverse zone.")
    if has_cidr != has_protocol:
        raise ConfigError("protocol and cidr must be set together.")
    if has_cidr and (reverse_prefix(params["cidr"]).version == 4) != (params["protocol"].lower() == "ipv4"):
        raise ConfigError("cidr %s does not match protocol %s." % (params["cidr"], params["protocol"]))
    _check_ranges(params)
    _check_servers(params)
    _check_type_options(params, zone_type, creating)


def _check_type_options(params, zone_type, creating):
    if zone_type == "Forward" and (creating or params.get("nameservers") is not None) and not params.get("nameservers"):
        raise ConfigError("A Forward zone requires at least one entry in nameservers.")
    if zone_type != "Forward" and params.get("nameservers") is not None:
        raise ConfigError("nameservers only apply to a Forward zone.")
    if zone_type != "Forward" and params.get("policy") is not None:
        raise ConfigError("policy only applies to a Forward zone.")
    if zone_type == "Secondary" and (creating or params.get("primary_servers") is not None) and not params.get(
            "primary_servers"):
        raise ConfigError("A Secondary zone requires at least one entry in primary_servers.")
    if zone_type != "Secondary" and params.get("primary_servers") is not None:
        raise ConfigError("primary_servers only apply to a Secondary zone.")


def primary_servers_body(servers):
    out = []
    for server in servers:
        entry = {"ip": server["ip"], "port": server["port"]}
        if server.get("tsig_key_id") is not None:
            entry.update(secure_sync=True, tsig_key_id=server["tsig_key_id"])
        out.append(entry)
    return out


def create_body(params, view_id, zone_type, network_scope):
    body = {"view_id": view_id, "zone_type": zone_type, "network_scope": network_scope}
    if params.get("name"):
        body["name"] = params["name"]
    for field in ("protocol", "cidr", "primary_name_server", "zone_acl_id", "nameservers", "business_unit_ids") \
            + SCALAR_FIELDS + KEY_FIELDS:
        if params.get(field) is not None:
            body[field] = params[field]
    if params.get("primary_servers") is not None:
        body["primary_servers"] = primary_servers_body(params["primary_servers"])
    return body


def _servers_match(want, have):
    if have is None or len(want) != len(have):
        return False
    for desired, held in zip(want, have):
        if not same_address(desired["ip"], held["ip"]) or desired["port"] != held["port"]:
            return False
        if desired.get("tsig_key_id") is not None and desired["tsig_key_id"] != held.get("tsig_key_id"):
            return False
    return True


def _units_match(want, have):
    return bool(have) and want[0] == have[0] and sorted(want) == sorted(have)


def update_body(params, current):
    """Fields the user set whose value differs from current (a zone_to_result dict)."""
    body = {}
    for field in SCALAR_FIELDS + KEY_FIELDS:
        if params.get(field) is not None and params[field] != current.get(field):
            body[field] = params[field]
    server = params.get("primary_name_server")
    if server and not same_address(server, current.get("primary_name_server")):
        body["primary_name_server"] = server
    nameservers = params.get("nameservers")
    held = current.get("nameservers")
    if nameservers is not None and (held is None or len(held) != len(nameservers) or not all(
            same_address(a, b) for a, b in zip(nameservers, held))):
        body["nameservers"] = nameservers
    if params.get("primary_servers") is not None and not _servers_match(params["primary_servers"],
                                                                        current.get("primary_servers")):
        body["primary_servers"] = primary_servers_body(params["primary_servers"])
    units = params.get("business_unit_ids")
    if units is not None and not _units_match(units, current.get("business_unit_ids")):
        body["business_unit_ids"] = units
    return body


def replace_conflicts(params, current, view_id):
    """Messages for options that differ from current but cannot be changed on an existing zone."""
    conflicts = []
    if view_id is not None and view_id != current.get("view_id"):
        conflicts.append("view (%s -> %s)" % (current.get("view_id"), view_id))
    if params.get("name") and normalize_fqdn(params["name"]) != normalize_fqdn(current.get("name")):
        conflicts.append("name (%s -> %s)" % (current.get("name"), params["name"]))
    for field in REPLACE_FIELDS:
        want, have = params.get(field), current.get(field)
        if want is None:
            continue
        same = same_cidr(want, have) if field == "cidr" else str(want).lower() == str(have or "").lower()
        if not same:
            conflicts.append("%s (%s -> %s)" % (field, have, want))
    return conflicts


def zone_create_match(view_id, name, cidr):
    def match(details):
        try:
            if int(details.get("view_id")) != int(view_id):
                return False
        except (TypeError, ValueError):
            return False
        if name:
            return normalize_fqdn(details.get("name")) == name
        return cidr is not None and details.get("cidr") == cidr
    return match


def zone_update_match(zone_id):
    return lambda details: str(details.get("zone_id")) == str(zone_id)


def zone_delete_match(zone_id):
    return lambda details: str((details.get("delete") or {}).get("id")) == str(zone_id)
