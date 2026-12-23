# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0
"""IPAM node tree, container and subnet lookups, and the advisory next-free address and block searches."""

from __future__ import annotations

import ipaddress

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import APIError, ConfigError, OmniDDIError
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.tags import (
    apply_tags,
    check_tags,
    desired_tags,
    read_tags,
    tag_changes,
)

ROOT, FAMILY, CONTAINER, SUBNET = "ROOT", "FAMILY", "CONTAINER", "SUBNET"
MAX_DEPTH = 64
SUBNET_PAGE_SIZE = 200
MAX_COUNT = 100
MAX_EXCLUDE = 100
EXHAUSTED_CODES = ("NO_FREE_IP", "INSUFFICIENT_FREE_IPS", "NO_FREE_SUBNET")

NODE_FIELDS = ("id type parentId label subnetId cidr prefixLength protocol businessUnitId vlan owner tags description "
               "status createdOn updatedOn hasChildren")
NODE_BY_ID_QUERY = "query IpamNodeById($id: Int!) { ipSpaceNodeById(id: $id) { %s } }" % NODE_FIELDS
CHILDREN_QUERY = ("query IpamNodeChildren($parentId: Int, $search: String) { "
                  "ipSpaceChildren(parentId: $parentId, search: $search) { %s } }" % NODE_FIELDS)
ANCESTORS_QUERY = "query IpamNodeAncestors($nodeId: Int!) { ipSpaceAncestors(nodeId: $nodeId) { id } }"
SUBNETS_QUERY = ("query IpamSubnets($scope: IpScopeInput, $pagination: PaginationInput) { "
                 "managedSubnetsPaginated(scope: $scope, pagination: $pagination) { items { %s } total hasMore } }"
                 % NODE_FIELDS)
DHCP_CONFIG_QUERY = "query IpamDhcpConfig($id: Int!) { subnetById(id: $id) { id } }"


def parse_prefix(value):
    """Parses a CIDR and clears host bits, so equal networks compare equal whatever their spelling."""
    try:
        return ipaddress.ip_network(str(value).strip(), strict=False)
    except ValueError:
        raise ConfigError("%r is not a CIDR such as 192.0.2.0/24 or 2001:db8::/48" % value)


def check_network_address(value):
    """Returns the parsed network; refuses a CIDR with host bits set."""
    network = parse_prefix(value)
    address = ipaddress.ip_interface(str(value).strip()).ip
    if address != network.network_address:
        raise ConfigError("%s has host bits set; the network address is %s" % (str(value).strip(), network))
    return network


def protocol_of(network):
    return "IPv4" if network.version == 4 else "IPv6"


def node_prefix(node):
    cidr = (node or {}).get("cidr")
    if not cidr:
        return None
    try:
        return ipaddress.ip_network(str(cidr).strip(), strict=False)
    except ValueError:
        return None


def same_network(a, b):
    return a is not None and b is not None and a.version == b.version and a == b


def fetch_node(client, node_id):
    return client.query(NODE_BY_ID_QUERY, {"id": int(node_id)}).get("ipSpaceNodeById")


def fetch_node_of_type(client, node_id, node_type):
    node = fetch_node(client, node_id)
    if node is not None and node.get("type") != node_type:
        raise OmniDDIError("IP space node %s is a %s, not a %s" % (node_id, node.get("type"), node_type))
    return node


def children(client, parent_id=None):
    return client.query(CHILDREN_QUERY, {"parentId": parent_id}).get("ipSpaceChildren") or []


def ancestor_ids(client, node_id):
    rows = client.query(ANCESTORS_QUERY, {"nodeId": int(node_id)}).get("ipSpaceAncestors") or []
    return [row.get("id") for row in rows]


def has_dhcp_config(client, node_id):
    return client.query(DHCP_CONFIG_QUERY, {"id": int(node_id)}).get("subnetById") is not None


def parent_matches(client, wanted, node):
    """True when the node sits directly or indirectly under the wanted parent."""
    actual = node.get("parentId")
    if wanted is None or actual is None or int(wanted) == int(actual):
        return True
    return int(wanted) in [int(item) for item in ancestor_ids(client, node["id"]) if item is not None]


def _family_matches(node, target):
    protocol = (node.get("protocol") or "").lower()
    return not protocol or protocol == protocol_of(target).lower()


def _covers(held, target):
    return held.version == target.version and held.prefixlen < target.prefixlen and held.overlaps(target)


def resolve_cidr(client, cidr, node_type=None):
    """Finds the node holding exactly this CIDR by walking down the tree; None when absent or of another type."""
    target = parse_prefix(cidr)
    level = children(client, None)
    for _depth in range(MAX_DEPTH):
        if not level:
            return None
        descend = []
        for node in level:
            held = node_prefix(node)
            if held is not None and same_network(held, target):
                return node if not node_type or node.get("type") == node_type else None
            if not node.get("hasChildren"):
                continue
            if (held is not None and _covers(held, target)) or (held is None and _family_matches(node, target)):
                descend.append(node)
        level = [child for node in descend for child in children(client, node["id"])]
    raise OmniDDIError("the IP space tree is deeper than %d levels" % MAX_DEPTH)


def find_family(client, protocol):
    level = children(client, None)
    for _depth in range(2):
        for node in level:
            if node.get("type") == FAMILY and str(node.get("protocol") or "").lower() == protocol.lower():
                return node
        level = [child for node in level if node.get("type") == ROOT and node.get("hasChildren")
                 for child in children(client, node["id"])]
    return None


def deepest_container_below(client, parent_id, network):
    """The deepest container under parent_id that would hold network; None when parent_id is the right parent."""
    found = None
    current = parent_id
    for _depth in range(MAX_DEPTH):
        deeper = None
        for child in children(client, current):
            held = node_prefix(child)
            if (child.get("type") == CONTAINER and held is not None and held.version == network.version
                    and held.prefixlen < network.prefixlen and network.network_address in held):
                deeper = child
                break
        if deeper is None:
            return found
        found = deeper
        current = deeper["id"]
    return found


def list_subnets(client, search=None, filters=None, scope_node_id=None):
    pagination = {}
    if search:
        pagination["search"] = search
    if filters:
        pagination["filters"] = list(filters)
    variables = {"pagination": pagination}
    if scope_node_id:
        variables["scope"] = {"scopeNodeId": int(scope_node_id), "includeDescendants": True}
    return client.paginate(SUBNETS_QUERY, "managedSubnetsPaginated", variables, page_size=SUBNET_PAGE_SIZE,
                           sort_by="label")


def find_subnet_by_cidr(client, cidr):
    target = parse_prefix(cidr)
    for node in list_subnets(client, search=str(target)):
        if same_network(node_prefix(node), target):
            return node
    return None


def find_subnet_by_name(client, name, scope_node_id=None):
    """The subnet labelled exactly name (under scope_node_id when given); errors when several match."""
    matches = [node for node in list_subnets(client, search=name, scope_node_id=scope_node_id)
               if node.get("label") == name]
    if len(matches) > 1:
        raise OmniDDIError("%d subnets are named %r; identify the subnet by cidr or id" % (len(matches), name))
    return matches[0] if matches else None


def tag_filters_from(tags):
    """Turns {name: value} into tag.<name> EQ filters, sorted by name."""
    return [{"field": "tag.%s" % name, "operator": "EQ", "value": str(value)}
            for name, value in sorted((tags or {}).items())]


def split_tags(raw):
    """Splits a node's tag map into single-value tags and multi-value tags, skipping @inherited."""
    single, multi = {}, {}
    for name, value in (raw or {}).items() if isinstance(raw, dict) else ():
        if name == "@inherited" or value is None:
            continue
        if isinstance(value, list):
            multi[name] = [str(item) for item in value]
        else:
            single[name] = str(value)
    return single, multi


def matches_tags(raw, wanted):
    single, multi = split_tags(raw)
    return all(single.get(name) == str(value) or str(value) in multi.get(name, [])
               for name, value in (wanted or {}).items())


def matches_search(node, search):
    needle = (search or "").strip().lower()
    if not needle:
        return True
    return any(needle in str(node.get(key) or "").lower() for key in ("label", "cidr", "owner", "description"))


def walk_containers(client, parent_id=None, recursive=True, search=None, tags=None):
    """Containers under parent_id (or every root), filtered by search text and tag values, sorted by id."""
    found = []
    level = children(client, parent_id)
    for _depth in range(MAX_DEPTH):
        if not level:
            return sorted(found, key=lambda node: node.get("id") or 0)
        descend = []
        for node in level:
            node_type = node.get("type")
            if node_type == CONTAINER and matches_search(node, search) and matches_tags(node.get("tags"), tags):
                found.append(node)
            if node.get("hasChildren") and node_type != SUBNET and (node_type != CONTAINER or recursive):
                descend.append(node)
        level = [child for node in descend for child in children(client, node["id"])]
    raise OmniDDIError("the IP space tree is deeper than %d levels" % MAX_DEPTH)


def keep_configured_cidr(configured, actual):
    if configured and actual:
        try:
            if same_network(parse_prefix(configured), parse_prefix(actual)):
                return configured.strip()
        except ConfigError:
            pass
    return actual


def _text_or_none(value):
    return value if value not in (None, "") else None


def node_to_result(node, configured_cidr=None):
    tags, tags_list = split_tags(node.get("tags"))
    return {
        "id": node.get("id"),
        "type": node.get("type"),
        "parent_id": node.get("parentId"),
        "name": node.get("label"),
        "cidr": keep_configured_cidr(configured_cidr, node.get("cidr")),
        "protocol": node.get("protocol"),
        "prefix_length": node.get("prefixLength"),
        "status": node.get("status"),
        "vlan": _text_or_none(node.get("vlan")),
        "owner": _text_or_none(node.get("owner")),
        "description": _text_or_none(node.get("description")),
        "business_unit_id": node.get("businessUnitId"),
        "has_children": node.get("hasChildren"),
        "created_on": node.get("createdOn"),
        "updated_on": node.get("updatedOn"),
        "tags": tags,
        "tags_list": tags_list,
    }


def managed_tags(params):
    """The desired own tags, or None when the task leaves tags alone."""
    if params.get("tags") is None and params.get("tags_list") is None:
        return None
    return desired_tags(params.get("tags"), params.get("tags_list"))


def check_managed_tags(module, object_type, object_id):
    """Fails before any write, check mode included, when a task's tag is unknown or has an invalid value."""
    check_tags(module.client, object_type, managed_tags(module.params), object_id,
               module.params.get("purge_tags", True))


def with_own_tags(client, object_type, result):
    tags, tags_list = read_tags(client, object_type, result["id"])
    return dict(result, tags=tags, tags_list=tags_list)


def predict_tags(result, params):
    """The result's tags as they will be once the task's tags are applied."""
    if managed_tags(params) is None:
        return result
    keep = not params.get("purge_tags", True)
    tags = dict(result.get("tags") or {}) if keep else {}
    tags_list = dict(result.get("tags_list") or {}) if keep else {}
    for name, value in (params.get("tags") or {}).items():
        tags[name] = str(value)
        tags_list.pop(name, None)
    for name, values in (params.get("tags_list") or {}).items():
        tags_list[name] = [str(value) for value in values or []]
        tags.pop(name, None)
    return dict(result, tags=tags, tags_list=tags_list)


def plan_and_apply_tags(module, object_type, object_id):
    """Returns the tag changes the task makes; applies them unless in check mode."""
    desired = managed_tags(module.params)
    if desired is None:
        return {}
    purge = module.params.get("purge_tags", True)
    if module.check_mode:
        return tag_changes(module.client, object_type, object_id, desired, purge)
    return apply_tags(module.client, object_type, object_id, desired, purge)


def _target(value, id_key, cidr_key):
    if isinstance(value, bool) or value in (None, ""):
        raise ConfigError("a subnet or container id or CIDR is required")
    if isinstance(value, int) or str(value).strip().isdigit():
        number = int(value)
        if number <= 0:
            raise ConfigError("the id must be a positive integer")
        return {id_key: number}
    return {cidr_key: str(check_network_address(value))}


def _check_count(count, excluded):
    if not 1 <= int(count) <= MAX_COUNT:
        raise ConfigError("count must be between 1 and %d" % MAX_COUNT)
    if excluded > MAX_EXCLUDE:
        raise ConfigError("exclude can list at most %d entries (for next free subnets, minus count - 1)" % MAX_EXCLUDE)


def _exhausted(err):
    return isinstance(err, APIError) and err.code in EXHAUSTED_CODES


def next_free_ips(client, subnet, count=1, exclude=None):
    """Returns count distinct free addresses in the subnet (id or CIDR) without reserving them; [] when too few."""
    excluded = []
    for item in exclude or []:
        try:
            excluded.append(str(ipaddress.ip_address(str(item).strip())))
        except ValueError:
            raise ConfigError("exclude entry %r is not an IP address" % item)
    _check_count(count, len(excluded))
    query = _target(subnet, "subnet_id", "subnet_cidr")
    query["count"] = int(count)
    if excluded:
        query["exclude"] = excluded
    try:
        data = client.get("/ipam/next-free-ip", query) or {}
    except APIError as err:
        if _exhausted(err):
            return []
        raise
    addresses = [str(ipaddress.ip_address(item)) for item in data.get("addresses") or []]
    if len(set(addresses)) != len(addresses):
        raise OmniDDIError("OmniDDI returned the same free address more than once: %s" % ", ".join(addresses))
    return addresses if len(addresses) == int(count) else []


def next_free_block(client, container, prefix_length, exclude=None):
    """The lowest free block of prefix_length in the container (id or CIDR); None when there is none."""
    query = _target(container, "container_id", "container_cidr")
    query["prefix_length"] = int(prefix_length)
    if exclude:
        query["exclude"] = [str(item) for item in exclude]
    try:
        data = client.get("/ipam/next-free-subnet", query) or {}
    except APIError as err:
        if _exhausted(err):
            return None
        raise
    try:
        return ipaddress.ip_network(str(data.get("cidr")).strip(), strict=False)
    except ValueError:
        raise OmniDDIError("OmniDDI returned an invalid free block %r" % data.get("cidr"))


def next_free_subnets(client, container, prefix_length, count=1, exclude=None):
    """Returns count non-overlapping free CIDRs without reserving them; [] when too few.

    The API returns one block per call, so each call excludes the blocks already chosen.
    """
    excluded = [str(parse_prefix(item)) for item in exclude or []]
    _check_count(count, len(excluded) + int(count) - 1)
    if not 1 <= int(prefix_length) <= 128:
        raise ConfigError("prefix_length must be between 1 and 128")
    chosen = []
    for _index in range(int(count)):
        block = next_free_block(client, container, prefix_length, excluded + [str(item) for item in chosen])
        if block is None:
            return []
        if any(block.overlaps(item) for item in chosen):
            raise OmniDDIError("OmniDDI returned %s again although it was excluded" % block)
        chosen.append(block)
    return [str(item) for item in chosen]
