# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0
"""DNS record types, value forms, request bodies and comparison with what OmniDDI holds."""

from __future__ import annotations

import json

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.common import canonical_ip, normalize_fqdn
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import ConfigError

APEX = "@"
MAX_TTL = 2147483647
SUPPORTED_TYPES = (
    "A", "AAAA", "AFSDB", "ANAME", "CAA", "CNAME", "DNAME", "DNSKEY", "DS", "EUI48", "EUI64",
    "HINFO", "HTTPS", "ISDN", "LOC", "MB", "MD", "MF", "MG", "MR", "MX", "NAPTR", "NS", "PTR",
    "PX", "RP", "RRSIG", "RT", "SOA", "SPF", "SRV", "SSHFP", "SVCB", "TLSA", "TXT", "URI", "X25",
)
MULTI_VALUE_TYPES = frozenset(("A", "AAAA", "NS", "PTR", "SPF", "TXT"))
SINGLE_VALUE_TYPES = frozenset(("CNAME", "DNAME", "DNSKEY", "EUI48", "EUI64", "LOC", "MB", "MD", "MF", "MG", "MR",
                                "RRSIG", "SOA", "X25"))
OBJECT_SHAPED_TYPES = frozenset(("HTTPS", "ISDN", "PX", "RP", "RT", "SVCB"))
HOSTNAME_TYPES = frozenset(("CNAME", "DNAME", "MB", "MD", "MF", "MG", "MR", "NS", "PTR"))
# OmniDDI re-validates the stored target of these types on every PUT, and rejects it unless the PUT carries one.
TARGET_RESENT_TYPES = SINGLE_VALUE_TYPES & HOSTNAME_TYPES
ADDRESS_TYPES = frozenset(("A", "AAAA"))
TYPED_BLOCKS = {"MX": "mx", "SRV": "srv", "CAA": "caa"}
FORMS = ("values", "mx", "srv", "caa", "data")
BLOCK_FIELDS = {
    "mx": (("preference", ("preference",)), ("exchange", ("exchange",))),
    "srv": (("priority", ("priority",)), ("weight", ("weight",)), ("port", ("port",)), ("host", ("host", "target"))),
    "caa": (("flag", ("flag", "flags")), ("tag", ("tag",)), ("value", ("value", "val"))),
}
HOST_FIELDS = frozenset(("exchange", "host"))
INT_FIELDS = frozenset(("preference", "priority", "weight", "port", "flag"))


def record_type(value):
    text = str(value or "").strip().upper()
    if text not in SUPPORTED_TYPES:
        raise ConfigError("type must be one of %s, got %r." % (", ".join(SUPPORTED_TYPES), value))
    return text


def is_string_type(rtype):
    return rtype in MULTI_VALUE_TYPES or rtype in SINGLE_VALUE_TYPES


def allowed_forms(rtype):
    if is_string_type(rtype):
        return ("values",)
    if rtype in TYPED_BLOCKS:
        return (TYPED_BLOCKS[rtype], "data")
    return ("data",)


def normalize_record_name(name, zone_name=None):
    """Lower-cases and trims an owner name; an absolute name inside the zone becomes relative."""
    text = str(name or "").strip().lower()
    if not text:
        return APEX
    zone = normalize_fqdn(zone_name) if zone_name else None
    if zone and text.endswith(".") and text != ".":
        bare = text[:-1]
        if bare == zone:
            return APEX
        if bare.endswith("." + zone):
            return bare[:-len(zone) - 1]
    return text


def record_fqdn(name, zone_name):
    zone = normalize_fqdn(zone_name) or ""
    owner = normalize_record_name(name)
    if owner == APEX:
        return zone
    if owner.endswith("."):
        return owner[:-1]
    return "%s.%s" % (owner, zone) if zone else owner


def value_key(rtype, value):
    text = str(value).strip()
    if rtype in HOSTNAME_TYPES:
        return normalize_fqdn(text)
    if rtype in ADDRESS_TYPES:
        return canonical_ip(text)
    return str(value)


def _present_forms(params):
    return [form for form in FORMS if params.get(form) not in (None, [], "")]


def validate_record(params, rtype, require_form=True):
    """Checks the value form against the type; an update may leave every form out."""
    forms = _present_forms(params)
    allowed = allowed_forms(rtype)
    if not forms and require_form:
        raise ConfigError("%s records need %s." % (rtype, " or ".join(allowed)))
    if len(forms) > 1:
        raise ConfigError("Set only one of %s." % ", ".join(forms))
    if forms and forms[0] not in allowed:
        raise ConfigError('%s records are configured with %s, not "%s".' % (rtype, " or ".join(allowed), forms[0]))
    ttl = params.get("ttl")
    if ttl is not None and not 1 <= ttl <= MAX_TTL:
        raise ConfigError("ttl must be between 1 and %d." % MAX_TTL)
    values = params.get("values") or []
    if any(not str(value).strip() for value in values):
        raise ConfigError("values must not contain empty strings.")
    if rtype in SINGLE_VALUE_TYPES and len(values) != 1:
        raise ConfigError("%s records take exactly one value." % rtype)
    _validate_disabled(params.get("disabled_values"), values, rtype)
    if forms and forms[0] == "data":
        desired_payload(params)


def _validate_disabled(disabled, values, rtype):
    if disabled is None:
        return
    if rtype not in MULTI_VALUE_TYPES:
        raise ConfigError("disabled_values only applies to %s records." % ", ".join(sorted(MULTI_VALUE_TYPES)))
    keys = [value_key(rtype, value) for value in values]
    unknown = [value for value in disabled if value_key(rtype, value) not in keys]
    if unknown:
        raise ConfigError("disabled_values must be listed in values: %s." % ", ".join(unknown))
    disabled_keys = set(value_key(rtype, value) for value in disabled)
    if keys and all(key in disabled_keys for key in keys):
        raise ConfigError("At least one value must stay enabled.")


def desired_payload(params):
    data = params.get("data")
    if isinstance(data, str):
        try:
            return json.loads(data)
        except ValueError as err:
            raise ConfigError("data is not valid JSON: %s" % err)
    return data


def _blocks(form, items):
    out = []
    for item in items:
        block = {}
        for field, _keys in BLOCK_FIELDS[form]:
            block[field] = item.get(field)
        out.append(block)
    return out


def expand_values(rtype, values):
    values = list(values)
    return values[0] if len(values) == 1 or rtype in SINGLE_VALUE_TYPES else values


def expand_data(params, rtype):
    form = _present_forms(params)[0]
    if form == "values":
        return expand_values(rtype, params["values"])
    if form == "data":
        return desired_payload(params)
    return _blocks(form, params[form])


def unwrap_tokens(data):
    if data is None:
        return []
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        if isinstance(data.get("values"), list):
            return data["values"]
        if "data" in data:
            return unwrap_tokens(data["data"])
        return [data]
    return [data]


def remote_tokens(dto):
    """Returns (tokens, enabled flags) from the record's value states, else from its data payload."""
    states = dto.get("values")
    if isinstance(states, list):
        return [state.get("value") for state in states], [state.get("enabled") is not False for state in states]
    tokens = unwrap_tokens(dto.get("data"))
    return tokens, [True] * len(tokens)


def token_string(token):
    if isinstance(token, bool):
        return "true" if token else "false"
    if isinstance(token, float) and token.is_integer():
        return str(int(token))
    if isinstance(token, (dict, list)):
        return json.dumps(token, sort_keys=True, separators=(",", ":"))
    return str(token)


def _pick(item, keys):
    for key in keys:
        if key in item and item[key] is not None:
            return item[key]
    return None


def parse_blocks(form, tokens):
    """Returns typed blocks parsed from tokens, or None when any token does not fit the form."""
    out = []
    for token in tokens:
        if not isinstance(token, dict):
            return None
        block = {}
        for field, keys in BLOCK_FIELDS[form]:
            value = _pick(token, keys)
            if field in INT_FIELDS:
                try:
                    value = int(value)
                except (TypeError, ValueError):
                    return None
            elif not isinstance(value, str):
                return None
            block[field] = value
        out.append(block)
    return out or None


def rdata(rtype, token):
    form = TYPED_BLOCKS.get(rtype)
    block = parse_blocks(form, [token]) if form else None
    if block is None:
        return token_string(token)
    block = block[0]
    if form == "mx":
        return "%s %s" % (block["preference"], block["exchange"])
    if form == "srv":
        return "%s %s %s %s" % (block["priority"], block["weight"], block["port"], block["host"])
    return '%s %s "%s"' % (block["flag"], block["tag"], block["value"])


def _canonical_json(value):
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, list):
        return [_canonical_json(item) for item in value]
    if isinstance(value, dict):
        return dict((key, _canonical_json(item)) for key, item in value.items())
    return value


def _same_block(form, want, have):
    for field, _keys in BLOCK_FIELDS[form]:
        left, right = want.get(field), have.get(field)
        if field in HOST_FIELDS:
            left, right = normalize_fqdn(left), normalize_fqdn(right)
        elif field == "tag":
            left, right = str(left).lower(), str(right).lower()
        if left != right:
            return False
    return True


def data_matches(params, rtype, tokens):
    form = _present_forms(params)[0]
    if form == "values":
        desired = params["values"]
        return len(desired) == len(tokens) and all(
            value_key(rtype, want) == value_key(rtype, token_string(have)) for want, have in zip(desired, tokens))
    if form == "data":
        return _canonical_json(unwrap_tokens(desired_payload(params))) == _canonical_json(tokens)
    have = parse_blocks(form, tokens)
    want = _blocks(form, params[form])
    return have is not None and len(have) == len(want) and all(
        _same_block(form, left, right) for left, right in zip(want, have))


def enabled_flags(rtype, values, disabled=None, current=None):
    """Flags for values; without disabled, values disabled in current (value -> enabled) stay disabled."""
    if rtype not in MULTI_VALUE_TYPES:
        return None
    if disabled is not None:
        off = set(value_key(rtype, value) for value in disabled)
    else:
        off = set(key for key, enabled in (current or {}).items() if not enabled)
    return [value_key(rtype, value) not in off for value in values]


def current_states(rtype, tokens, enabled):
    return dict((value_key(rtype, token_string(token)), flag) for token, flag in zip(tokens, enabled))


def create_body(params, rtype, zone_id, name):
    body = {"zone_id": zone_id, "name": name, "type": rtype, "data": expand_data(params, rtype)}
    if params.get("ttl") is not None:
        body["ttl"] = params["ttl"]
    if params.get("record_set_ordering"):
        body["record_set_ordering"] = params["record_set_ordering"]
    if params.get("values") is not None:
        flags = enabled_flags(rtype, params["values"], params.get("disabled_values"))
        if flags and not all(flags):
            body["enabled_flags"] = flags
    return body


def config_body(params, rtype, name):
    """The full configuration PUT after reactivating a record: the create body without zone_id, flags always."""
    body = create_body(params, rtype, None, name)
    body.pop("zone_id")
    if params.get("values") is not None and rtype in MULTI_VALUE_TYPES:
        body["enabled_flags"] = enabled_flags(rtype, params["values"], params.get("disabled_values"))
    return body


def update_body(params, rtype, name, dto):
    body = {}
    if name is not None and name != normalize_record_name(dto.get("name")):
        body["name"] = name
    current_ttl = dto.get("ttl") if dto.get("ttl") is not None else dto.get("effectiveTtl")
    if params.get("ttl") is not None and params["ttl"] != current_ttl:
        body["ttl"] = params["ttl"]
    ordering = params.get("record_set_ordering")
    if ordering and dto.get("recordSetOrdering") and ordering != dto["recordSetOrdering"]:
        body["record_set_ordering"] = ordering
    tokens, enabled = remote_tokens(dto)
    if not _present_forms(params):
        return _with_target(body, params, rtype, tokens)
    states = current_states(rtype, tokens, enabled)
    flags = None
    if params.get("values") is not None:
        flags = enabled_flags(rtype, params["values"], params.get("disabled_values"), states)
    flags_differ = params.get("disabled_values") is not None and flags != enabled
    if not data_matches(params, rtype, tokens) or flags_differ:
        body["data"] = expand_data(params, rtype)
        if flags is not None:
            body["enabled_flags"] = flags
    return _with_target(body, params, rtype, tokens)


def _with_target(body, params, rtype, tokens):
    if not body or "data" in body or rtype not in TARGET_RESENT_TYPES:
        return body
    if _present_forms(params):
        return dict(body, data=expand_data(params, rtype))
    return dict(body, data=token_string(tokens[0])) if tokens else body


def removal_body(rtype, remove, dto):
    """The PUT that drops the values in remove; None when none is held, {} when nothing would remain."""
    tokens, enabled = remote_tokens(dto)
    drop = set(value_key(rtype, value) for value in remove)
    kept = [(token_string(token), flag) for token, flag in zip(tokens, enabled)
            if value_key(rtype, token_string(token)) not in drop]
    if len(kept) == len(tokens):
        return None
    if not kept:
        return {}
    values = [value for value, _flag in kept]
    return {"data": expand_values(rtype, values), "enabled_flags": [flag for _value, flag in kept]}


def same_number(left, right):
    try:
        return left is not None and right is not None and int(left) == int(right)
    except (TypeError, ValueError):
        return False


def create_match(zone_id, name, rtype):
    def match(details):
        return (same_number(details.get("zone_id"), zone_id)
                and normalize_record_name(details.get("name")) == name
                and str(details.get("type") or "").upper() == rtype)
    return match


def record_id_match(record_id):
    return lambda details: same_number(details.get("record_id"), record_id)


def is_inactive_conflict(err, rtype):
    detail = str(getattr(err, "detail", "") or "").strip().lower()
    return (getattr(err, "status", None) == 400 and detail.startswith("an inactive %s record named " % rtype.lower())
            and "already exists" in detail)
