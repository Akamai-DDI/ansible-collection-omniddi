# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0
"""DHCP subnet settings, option comparison and host reservation lookups."""

from __future__ import annotations

import ipaddress
import json

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.client import eq_filter
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.common import canonical_ip
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import OmniDDIError
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.ipam import find_subnet_by_cidr, split_tags

OPTION_ARGS = dict(
    code=dict(type="int", required=True),
    data=dict(type="str", required=True),
    name=dict(type="str"),
    space=dict(type="str"),
    csv_format=dict(type="bool"),
    data_type=dict(type="str"),
)
OPTION_DESCRIPTORS = ("name", "space", "csv_format", "data_type")
POOL_ARGS = dict(
    pool=dict(type="str", required=True),
    name=dict(type="str"),
    client_class_id=dict(type="int"),
    option_data=dict(type="list", elements="dict", options=OPTION_ARGS),
)

SUBNET_FIELDS = ("id networkAddr prefix isDhcp6 config serverGroupId pools optionData viewId keaSubnetId createdOn "
                 "updatedOn subnet sharedNetworkId vlans { id } clientClasses { id }")
SUBNET_BY_ID_QUERY = "query DhcpSubnetById($id: Int!) { subnetById(id: $id) { %s } }" % SUBNET_FIELDS
RESERVATION_COUNT_QUERY = ("query DhcpSubnetReservationCount($subnetId: Int, $pagination: PaginationInput) { "
                           "hostReservationsPaginated(subnetId: $subnetId, pagination: $pagination) { total } }")
LEASE_COUNT_QUERY = ("query DhcpSubnetActiveLeaseCount($subnetId: Int, $pagination: PaginationInput) { "
                     "leasesPaginated(subnetId: $subnetId, pagination: $pagination) { total } }")

RESERVATION_FIELDS = "id name subnet_id server_group_id identifier_type identifier ip_address is_dhcp6 subnet description"
RESERVATION_BY_ID_QUERY = ("query HostReservationById($id: Int!) { hostReservationById(id: $id) { %s } }"
                           % RESERVATION_FIELDS)
RESERVATIONS_QUERY = ("query HostReservations($pagination: PaginationInput, $subnetId: Int) { "
                      "hostReservationsPaginated(pagination: $pagination, subnetId: $subnetId) { "
                      "items { %s tags } total hasMore } }" % RESERVATION_FIELDS)
IDENTIFIER_TYPES = {"MAC_ADDRESS": "Mac Address", "DUID": "DUID"}


def json_value(raw, default=None):
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except ValueError:
            return default
    return raw if raw is not None else default


def json_objects(raw):
    value = json_value(raw, [])
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def options_to_wire(options):
    wire = []
    for option in options or []:
        item = {"code": int(option["code"]), "data": str(option["data"])}
        item.update((key, option[key]) for key in OPTION_DESCRIPTORS if option.get(key) is not None)
        wire.append(item)
    return wire


def _remote_descriptor(remote, key):
    if key == "csv_format" and remote.get(key) is None:
        return remote.get("csv-format")
    return remote.get(key)


def _option_equal(want, have):
    try:
        if int(want["code"]) != int(have.get("code")):
            return False
    except (TypeError, ValueError):
        return False
    if str(want["data"]).strip() != str(have.get("data") or "").strip():
        return False
    for key in OPTION_DESCRIPTORS:
        remote = _remote_descriptor(have, key)
        if want.get(key) is None or remote is None:
            continue
        if key == "csv_format":
            if bool(want[key]) != bool(remote):
                return False
        elif str(want[key]).strip().lower() != str(remote).strip().lower():
            return False
    return True


def options_equal(want, have):
    """Compares in order by code and data, plus the descriptors set on both sides."""
    want, have = list(want or []), list(have or [])
    return len(want) == len(have) and all(_option_equal(a, b) for a, b in zip(want, have))


def _squash(text):
    return "".join(str(text or "").split())


def pools_to_wire(pools):
    wire = []
    for pool in pools or []:
        item = {"pool": str(pool["pool"]).strip()}
        if pool.get("name") is not None:
            item["name"] = pool["name"]
        if pool.get("client_class_id") is not None:
            item["client_class_id"] = pool["client_class_id"]
        if pool.get("option_data"):
            item["option_data"] = options_to_wire(pool["option_data"])
        wire.append(item)
    return wire


def _pool_equal(want, have):
    return (_squash(want["pool"]) == _squash(have.get("pool"))
            and (want.get("name") or None) == (have.get("name") or None)
            and want.get("client_class_id") == have.get("client_class_id")
            and options_equal(want.get("option_data"), json_objects(have.get("option_data"))))


def pools_equal(want, have):
    want, have = list(want or []), list(have or [])
    return len(want) == len(have) and all(_pool_equal(a, b) for a, b in zip(want, have))


def check_pool_range(pool):
    parts = [part.strip() for part in str(pool).split("-")]
    try:
        first, last = (ipaddress.ip_address(parts[0]), ipaddress.ip_address(parts[1])) if len(parts) == 2 else (
            None, None)
    except ValueError:
        first = last = None
    if first is None or first.version != last.version or last < first:
        raise OmniDDIError("pool %r must be a range such as 10.0.0.10-10.0.0.99 in one address family" % pool)


def json_subset(want, have):
    if isinstance(want, dict):
        return isinstance(have, dict) and all(key in have and json_subset(value, have[key])
                                              for key, value in want.items())
    if isinstance(want, list):
        return isinstance(have, list) and len(want) == len(have) and all(
            json_subset(a, b) for a, b in zip(want, have))
    return want == have


def fetch_dhcp_subnet(client, subnet_id):
    return client.query(SUBNET_BY_ID_QUERY, {"id": int(subnet_id)}).get("subnetById")


def _config(dto):
    config = json_value((dto or {}).get("config"), {})
    return config if isinstance(config, dict) else {}


def _ids(rows):
    return sorted(row.get("id") for row in rows or [] if isinstance(row, dict) and row.get("id") is not None)


def _dhcp_cidr(dto):
    for text in (dto.get("subnet"), "%s/%s" % (dto.get("networkAddr"), dto.get("prefix"))):
        try:
            return str(ipaddress.ip_network(str(text).strip(), strict=False))
        except ValueError:
            continue
    return None


def dhcp_subnet_to_result(dto):
    config = _config(dto)
    vlans = _ids(dto.get("vlans"))
    return {
        "id": dto.get("id"),
        "subnet_id": dto.get("id"),
        "server_group_id": dto.get("serverGroupId"),
        "cidr": _dhcp_cidr(dto),
        "is_dhcp6": dto.get("isDhcp6"),
        "pools": json_objects(dto.get("pools")),
        "option_data": json_objects(dto.get("optionData")),
        "lease_time": config.get("lease_time"),
        "lease_time_unit": config.get("lease_time_unit") or None,
        "enable_dhcp_service": config.get("enable_dhcp_service"),
        "enable_ddns": config.get("enable_ddns"),
        "ddns_config": config.get("ddns_config") or None,
        "vlan_id": vlans[0] if vlans else None,
        "view_id": dto.get("viewId"),
        "client_class_ids": _ids(dto.get("clientClasses")),
        "kea_subnet_id": dto.get("keaSubnetId"),
        "shared_network_id": dto.get("sharedNetworkId"),
        "created_on": dto.get("createdOn"),
        "updated_on": dto.get("updatedOn"),
    }


def _lease_changes(params, config):
    lease_time, unit = params.get("lease_time"), params.get("lease_time_unit")
    if lease_time is None:
        return {}
    if config.get("lease_time") == lease_time and (unit is None or config.get("lease_time_unit") == unit):
        return {}
    return {"lease_time": lease_time, "lease_time_unit": unit} if unit else {"lease_time": lease_time}


def settings_changes(params, dto):
    """The PUT /dhcp/subnets body holding only the settings the task sets that differ from OmniDDI."""
    dto = dto or {}
    config = _config(dto)
    body = {}
    if params.get("pools") is not None and not pools_equal(params["pools"], json_objects(dto.get("pools"))):
        body["pools"] = pools_to_wire(params["pools"])
    if params.get("option_data") is not None and not options_equal(params["option_data"],
                                                                   json_objects(dto.get("optionData"))):
        body["option_data"] = options_to_wire(params["option_data"])
    wanted_classes = params.get("client_class_ids")
    if wanted_classes is not None and sorted(set(wanted_classes)) != _ids(dto.get("clientClasses")):
        body["client_class_ids"] = sorted(set(wanted_classes))
    body.update(_lease_changes(params, config))
    for key in ("enable_dhcp_service", "enable_ddns"):
        if params.get(key) is not None and config.get(key) != params[key]:
            body[key] = params[key]
    ddns = params.get("ddns_config")
    if ddns is not None and not (config.get("ddns_config") and json_subset(ddns, config["ddns_config"])):
        body["ddns_config"] = ddns
    vlans = _ids(dto.get("vlans"))
    if params.get("vlan_id") is not None and (vlans[0] if vlans else None) != params["vlan_id"]:
        body["vlan_id"] = params["vlan_id"]
    return body


def _total(client, query, field, variables):
    return int((client.query(query, variables).get(field) or {}).get("total") or 0)


def count_dependents(client, subnet_id):
    """(host reservations, active leases) in the DHCP subnet."""
    reservations = _total(client, RESERVATION_COUNT_QUERY, "hostReservationsPaginated",
                          {"subnetId": int(subnet_id), "pagination": {"limit": 1, "offset": 0}})
    leases = _total(client, LEASE_COUNT_QUERY, "leasesPaginated", {"subnetId": int(subnet_id), "pagination": {
        "limit": 1, "offset": 0, "filters": [eq_filter("state", "ACTIVE")]}})
    return reservations, leases


def identifier_type_label(value):
    text = str(value or "").strip()
    if not text:
        return None
    return IDENTIFIER_TYPES.get(text.upper().replace(" ", "_"), text)


def canonical_identifier(value):
    return None if value in (None, "") else str(value).strip().lower().replace("-", ":")


def fetch_reservation(client, reservation_id):
    return client.query(RESERVATION_BY_ID_QUERY, {"id": int(reservation_id)}).get("hostReservationById")


def find_reservations(client, filters=None, subnet_id=None):
    variables = {"pagination": {"filters": list(filters)} if filters else {}}
    if subnet_id is not None:
        variables["subnetId"] = int(subnet_id)
    return client.paginate(RESERVATIONS_QUERY, "hostReservationsPaginated", variables, sort_by="id")


def find_reservation_by_name(client, name):
    rows = [row for row in find_reservations(client, [eq_filter("name", name)]) if row.get("name") == name]
    return rows[0] if rows else None


def reservation_holding(client, ip_address, exclude_id=None):
    """Another reservation already holding this address, if any."""
    wanted = canonical_ip(ip_address)
    for row in find_reservations(client, [eq_filter("ip_address", wanted)]):
        if row.get("id") != exclude_id and canonical_ip(row.get("ip_address")) == wanted:
            return row
    return None


def reservation_to_result(row):
    identifier_type = identifier_type_label(row.get("identifier_type"))
    identifier = row.get("identifier") or None
    tags, tags_list = split_tags(row.get("tags"))
    return {
        "id": row.get("id"),
        "name": row.get("name"),
        "ip_address": canonical_ip(row.get("ip_address")) or None,
        "subnet_id": row.get("subnet_id"),
        "subnet": row.get("subnet"),
        "server_group_id": row.get("server_group_id"),
        "identifier_type": identifier_type,
        "identifier": identifier,
        "mac_address": canonical_identifier(identifier) if identifier_type == "Mac Address" else None,
        "is_dhcp6": row.get("is_dhcp6"),
        "description": row.get("description"),
        "tags": tags,
        "tags_list": tags_list,
    }


def resolve_subnet_id(client, subnet):
    """A subnet id from an id or a CIDR; None when no IPAM subnet has the CIDR."""
    if isinstance(subnet, int) or str(subnet).strip().isdigit():
        return int(subnet)
    node = find_subnet_by_cidr(client, subnet)
    return node["id"] if node else None


def list_host_reservations(client, subnet=None, tag_filters=None):
    """Host reservations, optionally in one subnet (id or CIDR) and narrowed by tag.<Name> FilterInput dicts."""
    subnet_id = None
    if subnet not in (None, ""):
        subnet_id = resolve_subnet_id(client, subnet)
        if subnet_id is None:
            return []
    rows = find_reservations(client, tag_filters, subnet_id)
    return [reservation_to_result(row) for row in rows]
