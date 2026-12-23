# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0
"""DNS view, zone and record lookups and listings over the OmniDDI GraphQL API."""

from __future__ import annotations

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.client import eq_filter
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.common import normalize_fqdn
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.dns_records import (
    APEX,
    MULTI_VALUE_TYPES,
    TYPED_BLOCKS,
    normalize_record_name,
    parse_blocks,
    rdata,
    record_fqdn,
    remote_tokens,
)
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.dns_zones import zone_to_result
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import NotFoundError

PAGE_SIZE = 200
LIST_PAGE_SIZE = 500
LIST_MAX_PAGES = 200

VIEW_FIELDS = ("id name description priority zoneCount serverGroupIds matchDestinationsAclId matchRecursiveOnly "
               "recursion allowRecursionAclId forwarders { ip port } forwardOnly maxCacheTtl maxNcacheTtl "
               "allowQueryAclId allowUpdateAclId aclDetails { id } createdOn updatedOn tags")
ZONE_FIELDS = ("id name zoneType networkScope viewId viewName recordsCount configJson createdOn updatedOn "
               "soa { ttl nttl serial refresh retry expire primaryNameServer } zoneTransferTsigKeyId "
               "dynamicDnsTsigKeyId secondarySyncTsigKeyId businessUnits { id } primaryBusinessUnit { id } tags")
RECORD_FIELDS = ("id zoneId name type ttl effectiveTtl data zoneName viewId viewName isActive isAutoCreated "
                 "createdOn updatedOn recordSetOrdering values { value enabled index } tags")

VIEW_BY_ID_QUERY = "query ViewByID($id: Int!) { viewById(id: $id) { %s } }" % VIEW_FIELDS
VIEWS_QUERY = ("query Views($pagination: PaginationInput) { viewsPaginated(pagination: $pagination) "
               "{ items { %s } total hasMore } }" % VIEW_FIELDS)
ZONE_BY_ID_QUERY = "query ZoneByID($id: Int!) { zoneById(id: $id) { %s } }" % ZONE_FIELDS
ZONES_QUERY = ("query Zones($pagination: PaginationInput, $viewId: Int) { zonesPaginated(pagination: $pagination, "
               "viewId: $viewId) { items { %s } total hasMore } }" % ZONE_FIELDS)
USER_RECORDS_QUERY = ("query ZoneUserRecords($zoneId: Int, $pagination: PaginationInput) { "
                      "recordsPaginated(zoneId: $zoneId, pagination: $pagination) { total } }")
RECORD_BY_ID_QUERY = "query RecordById($id: Int!) { recordById(id: $id) { %s } }" % RECORD_FIELDS
RECORD_BY_KEY_QUERY = ("query RecordByKey($zoneId: Int!, $recordType: String!, $pagination: PaginationInput) { "
                       "recordsPaginated(zoneId: $zoneId, recordType: $recordType, pagination: $pagination) "
                       "{ items { %s } } }" % RECORD_FIELDS)
RECORDS_QUERY = ("query Records($zoneId: Int, $pagination: PaginationInput) { recordsPaginated(zoneId: $zoneId, "
                 "pagination: $pagination) { items { %s } total hasMore } }" % RECORD_FIELDS)


def exact_filter(field, value):
    return eq_filter(field, value, case_insensitive=False)


def tag_filters(tags):
    """GraphQL filters matching objects whose tag <name> equals <value> (case-insensitive), for each pair."""
    return [{"field": "tag.%s" % name, "operator": "EQ", "value": str(value)} for name, value in (tags or {}).items()]


def view_to_result(dto):
    return {
        "id": dto.get("id"),
        "name": dto.get("name"),
        "description": dto.get("description") or None,
        "priority": dto.get("priority"),
        "zone_count": dto.get("zoneCount"),
        "server_group_ids": sorted(dto.get("serverGroupIds") or []),
        "recursion": dto.get("recursion"),
        "forward_only": dto.get("forwardOnly"),
        "match_recursive_only": dto.get("matchRecursiveOnly"),
        "forwarders": None if dto.get("forwarders") is None else [
            {"ip": item.get("ip"), "port": item.get("port")} for item in dto["forwarders"]],
        "allow_recursion_acl_id": dto.get("allowRecursionAclId"),
        "match_destinations_acl_id": dto.get("matchDestinationsAclId"),
        "allow_query_acl_id": dto.get("allowQueryAclId"),
        "allow_update_acl_id": dto.get("allowUpdateAclId"),
        "view_acl_id": (dto.get("aclDetails") or {}).get("id"),
        "max_cache_ttl": dto.get("maxCacheTtl"),
        "max_ncache_ttl": dto.get("maxNcacheTtl"),
        "created_on": dto.get("createdOn"),
        "updated_on": dto.get("updatedOn"),
        "tags": dto.get("tags"),
    }


def record_to_result(dto):
    rtype = str(dto.get("type") or "").upper()
    tokens, enabled = remote_tokens(dto)
    rendered = [rdata(rtype, token) for token in tokens]
    active = dto.get("isActive") is not False
    result = {
        "id": dto.get("id"),
        "zone_id": dto.get("zoneId"),
        "zone": dto.get("zoneName"),
        "view_id": dto.get("viewId"),
        "view": dto.get("viewName"),
        "name": normalize_record_name(dto.get("name")),
        "fqdn": record_fqdn(dto.get("name"), dto.get("zoneName")),
        "type": rtype,
        "ttl": dto.get("ttl") if dto.get("ttl") is not None else dto.get("effectiveTtl"),
        "effective_ttl": dto.get("effectiveTtl"),
        "rdata": rendered,
        "disabled_values": [value for value, flag in zip(rendered, enabled) if not flag],
        "data": dto.get("data"),
        "active": active,
        "enabled": active and (not enabled or any(enabled)),
        "is_auto_created": dto.get("isAutoCreated") is True,
        "record_set_ordering": dto.get("recordSetOrdering") or None,
        "created_on": dto.get("createdOn"),
        "updated_on": dto.get("updatedOn"),
        "tags": dto.get("tags"),
    }
    if rtype in TYPED_BLOCKS:
        result[TYPED_BLOCKS[rtype]] = parse_blocks(TYPED_BLOCKS[rtype], tokens)
    if rtype not in MULTI_VALUE_TYPES:
        result["disabled_values"] = []
    return result


def view_by_id(client, view_id):
    return client.query(VIEW_BY_ID_QUERY, {"id": view_id}).get("viewById")


def find_views(client, name):
    variables = {"pagination": {"filters": [exact_filter("name", name)]}}
    items = client.paginate(VIEWS_QUERY, "viewsPaginated", variables, page_size=PAGE_SIZE, sort_by="id")
    return [item for item in items if item.get("name") == name]


def resolve_view_id(client, view=None, view_id=None):
    if view_id is not None:
        return view_id
    found = find_views(client, view)
    if not found:
        raise NotFoundError('No DNS view is named "%s".' % view)
    return found[0]["id"]


def zone_by_id(client, zone_id):
    return client.query(ZONE_BY_ID_QUERY, {"id": zone_id}).get("zoneById")


def find_zones(client, name=None, view_id=None, filters=None):
    """Zones in view_id (or every view), optionally only those whose normalised name equals name."""
    wanted = normalize_fqdn(name) if name else None
    variables = {"pagination": {"filters": list(filters or []) + ([eq_filter("name", wanted)] if wanted else [])}}
    if view_id is not None:
        variables["viewId"] = view_id
    items = client.paginate(ZONES_QUERY, "zonesPaginated", variables, page_size=PAGE_SIZE, sort_by="id")
    return [item for item in items if wanted is None or normalize_fqdn(item.get("name")) == wanted]


def find_zone(client, view_id, name):
    found = find_zones(client, name, view_id)
    return found[0] if found else None


def resolve_zone(client, zone=None, zone_id=None, view=None, view_id=None):
    """The zone dto named by id, or by name within a view; raises NotFoundError when missing or ambiguous."""
    if zone_id is not None:
        dto = zone_by_id(client, zone_id)
        if dto is None:
            raise NotFoundError("No DNS zone has id %s." % zone_id)
        return dto
    if view is not None or view_id is not None:
        view_id = resolve_view_id(client, view, view_id)
    found = find_zones(client, zone, view_id)
    if not found:
        where = ' in view "%s"' % (view or view_id) if view or view_id else ""
        raise NotFoundError('No DNS zone is named "%s"%s.' % (zone, where))
    if len(found) > 1:
        raise NotFoundError('The DNS zone "%s" exists in several views (%s); set view.' % (
            zone, ", ".join(sorted(str(item.get("viewName")) for item in found))))
    return found[0]


def count_user_records(client, zone_id):
    variables = {"zoneId": zone_id, "pagination": {"limit": 1, "filters": [
        {"field": "isAutoCreated", "operator": "EQ", "value": False}]}}
    return (client.query(USER_RECORDS_QUERY, variables).get("recordsPaginated") or {}).get("total") or 0


def record_by_id(client, record_id, include_inactive=False):
    dto = client.query(RECORD_BY_ID_QUERY, {"id": record_id}).get("recordById")
    if dto is None or (dto.get("isActive") is False and not include_inactive):
        return None
    return dto


def find_record(client, zone_id, name, rtype, active=True):
    """The record set (zone, owner name, type) in the given active state, or None."""
    name = normalize_record_name(name)
    name_filters = [{"field": "name", "operator": "EQ", "value": name}]
    if name == APEX:
        name_filters.append({"field": "name", "operator": "IS_NULL"})
    for name_filter in name_filters:
        variables = {"zoneId": zone_id, "recordType": rtype, "pagination": {
            "limit": PAGE_SIZE, "filters": [name_filter, {"field": "isActive", "operator": "EQ", "value": active}]}}
        items = (client.query(RECORD_BY_KEY_QUERY, variables).get("recordsPaginated") or {}).get("items") or []
        for item in items:
            if normalize_record_name(item.get("name")) == name and str(item.get("type") or rtype).upper() == rtype:
                return item
    return None


def list_views(client, view_id=None, name=None, tag_filters=None):
    if view_id is not None:
        dto = view_by_id(client, view_id)
        items = [dto] if dto and (name is None or dto.get("name") == name) else []
    else:
        filters = list(tag_filters or []) + ([exact_filter("name", name)] if name else [])
        items = client.paginate(VIEWS_QUERY, "viewsPaginated", {"pagination": {"filters": filters}},
                                page_size=PAGE_SIZE, sort_by="id")
        items = [item for item in items if name is None or item.get("name") == name]
    return sorted((view_to_result(item) for item in items), key=lambda item: item["id"] or 0)


def list_zones(client, view=None, view_id=None, name=None, zone_id=None, tag_filters=None):
    if zone_id is not None:
        dto = zone_by_id(client, zone_id)
        items = [dto] if dto else []
    else:
        if view is not None or view_id is not None:
            try:
                view_id = resolve_view_id(client, view, view_id)
            except NotFoundError:
                return []
        items = find_zones(client, name, view_id, tag_filters)
    return sorted((zone_to_result(item) for item in items), key=lambda item: item["id"] or 0)


def _record_scope(client, view, zone, zone_id):
    """(zoneId variable, extra filters) for the records grid, or None when the view or zone does not exist."""
    if zone_id is not None:
        return zone_id, []
    if zone is not None:
        try:
            view_id = resolve_view_id(client, view) if view is not None else None
        except NotFoundError:
            return None
        ids = [item["id"] for item in find_zones(client, zone, view_id)]
        if not ids:
            return None
        if len(ids) == 1:
            return ids[0], []
        return None, [{"field": "zone_id", "operator": "IN", "values": ids}]
    if view is not None:
        return None, [{"field": "viewName", "operator": "EQ", "value": view, "caseInsensitive": False}]
    return None, []


def find_records(client, view=None, zone=None, record_types=None, name=None, tag_filters=None, zone_id=None):
    """Active records matching every given criterion, as record_to_result dicts sorted by id.

    tag_filters are GraphQL FilterInput dicts such as {"field": "tag.Environment", "operator": "EQ", "value": "prod"}.
    """
    scope = _record_scope(client, view, zone, zone_id)
    if scope is None:
        return []
    scoped_zone, filters = scope
    filters = filters + list(tag_filters or [])
    types = sorted(set(str(item).upper() for item in record_types or []))
    if types:
        filters.append({"field": "type", "operator": "IN", "values": types})
    owner = normalize_record_name(name) if name is not None else None
    name_filters = [None]
    if owner is not None:
        name_filters = [{"field": "name", "operator": "EQ", "value": owner}]
        if owner == APEX:
            name_filters.append({"field": "name", "operator": "IS_NULL"})
    found = {}
    for name_filter in name_filters:
        variables = {"pagination": {"filters": filters + ([name_filter] if name_filter else [])}}
        if scoped_zone is not None:
            variables["zoneId"] = scoped_zone
        for item in client.paginate(RECORDS_QUERY, "recordsPaginated", variables, page_size=LIST_PAGE_SIZE,
                                    max_pages=LIST_MAX_PAGES, sort_by="id"):
            found.setdefault(item.get("id"), item)
    results = [record_to_result(item) for item in found.values()]
    results = [item for item in results if item["active"] and (not types or item["type"] in types)
               and (owner is None or item["name"] == owner)]
    return sorted(results, key=lambda item: item["id"] or 0)


def list_records(client, view=None, zone=None, record_types=None, name=None, tag_filters=None, zone_id=None):
    """find_records results with the rendered values also under "values", for the inventory plugin."""
    found = find_records(client, view, zone, record_types, name, tag_filters, zone_id)
    return [dict(item, values=list(item["rdata"])) for item in found]
