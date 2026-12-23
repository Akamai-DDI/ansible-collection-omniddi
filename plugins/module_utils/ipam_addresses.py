# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0
"""IPAM address lookups, next-free allocation and static address records."""

from __future__ import annotations

import ipaddress

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import (
    APIError,
    OmniDDIError,
    PageOverflowError,
    is_ambiguous,
)
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.lifecycle import WriteSpec

ADDRESS_FIELDS = "id ipAddress status hostname subnetId"
ADDRESS_BY_ID_QUERY = "query IpamAddressById($id: Int!) { unifiedIp(ipAddressId: $id) { %s } }" % ADDRESS_FIELDS
ADDRESS_SEARCH_QUERY = ("query IpamAddresses($scope: IpScopeInput, $pagination: PaginationInput) { "
                        "managedIpsPaginated(scope: $scope, pagination: $pagination) { items { %s } hasMore } }"
                        % ADDRESS_FIELDS)
SEARCH_PAGE_SIZE = 100
SEARCH_MAX_PAGES = 20
ALLOCATE_PATH = "/ipam/next-free-ip/allocate"
BUSY_ATTEMPTS = 5
BUSY_INTERVAL = (1.0, 10.0)


def fetch_address(client, address_id):
    return client.query(ADDRESS_BY_ID_QUERY, {"id": int(address_id)}).get("unifiedIp")


def search_addresses(client, subnet_id, text):
    variables = {}
    if subnet_id:
        variables["scope"] = {"scopeNodeId": int(subnet_id), "includeDescendants": False}
    rows = []
    for page in range(SEARCH_MAX_PAGES):
        variables["pagination"] = {"limit": SEARCH_PAGE_SIZE, "offset": page * SEARCH_PAGE_SIZE, "search": text}
        data = client.query(ADDRESS_SEARCH_QUERY, variables).get("managedIpsPaginated") or {}
        rows.extend(row for row in data.get("items") or [] if row.get("id"))
        if not data.get("hasMore"):
            return rows
    raise PageOverflowError("managedIpsPaginated returned more than %d items; narrow the query" % (
        SEARCH_PAGE_SIZE * SEARCH_MAX_PAGES))


def address_of(row):
    text = str((row or {}).get("ipAddress") or "").strip()
    try:
        return str(ipaddress.ip_interface(text).ip)
    except ValueError:
        return None


def normalize_name(value):
    return str(value or "").strip().lower().rstrip(".")


def holding_name(rows, subnet_id, name):
    return [row for row in rows if row.get("subnetId") == subnet_id and row.get("hostname") is not None
            and normalize_name(row["hostname"]) == normalize_name(name)]


def find_by_name(client, subnet_id, name):
    """Addresses in the subnet recorded for this hostname, lowest id first."""
    rows = holding_name(search_addresses(client, subnet_id, str(name).strip().rstrip(".")), subnet_id, name)
    return sorted(rows, key=lambda row: row["id"])


def find_by_ip(client, subnet_id, ip):
    wanted = str(ipaddress.ip_address(str(ip).strip()))
    for row in search_addresses(client, subnet_id, wanted):
        if row.get("subnetId") == subnet_id and address_of(row) == wanted:
            return row
    return None


def status_label(value):
    text = str(value or "")
    return text[:1].upper() + text[1:].lower() if text else None


def address_to_result(row, subnet_cidr=None):
    return {
        "id": row.get("id"),
        "ip_address": address_of(row),
        "name": row.get("hostname"),
        "subnet_id": row.get("subnetId"),
        "subnet_cidr": subnet_cidr,
        "status": status_label(row.get("status")),
    }


class AllocationResult:
    def __init__(self, record, warnings=None):
        self.record = record
        self.warnings = warnings or []


def _recover(client, subnet_id, name, before, cause):
    try:
        new = [row for row in find_by_name(client, subnet_id, name) if row["id"] not in before]
    except OmniDDIError:
        new = []
    if len(new) != 1:
        raise OmniDDIError("%s\nAn address may have been allocated in subnet %s for %s; check OmniDDI before "
                           "running the task again." % (cause, subnet_id, name))
    client.accepted_writes.append({"method": "POST", "path": ALLOCATE_PATH, "recovered_id": new[0]["id"]})
    return AllocationResult(new[0], ["Adopted address %s after the allocate request failed (%s)." % (
        address_of(new[0]), cause)])


def _allocate_once(lifecycle, client, subnet_id, name, body, before):
    try:
        outcome = lifecycle.write(WriteSpec("POST", ALLOCATE_PATH, body))
    except APIError as err:
        if err.code == "NO_FREE_IP":
            raise OmniDDIError("No free address in subnet %s: %s" % (subnet_id, err.detail))
        if err.code or not is_ambiguous(err):
            raise
        return _recover(client, subnet_id, name, before, err)
    except OmniDDIError as err:
        if not is_ambiguous(err):
            raise
        return _recover(client, subnet_id, name, before, err)
    data = outcome.result.data if outcome.result is not None else {}
    record_id = data.get("record_id")
    if not isinstance(record_id, int) or not record_id or not data.get("address"):
        return _recover(client, subnet_id, name, before, "OmniDDI returned an unreadable allocate response")
    subnet = data.get("subnet") if isinstance(data.get("subnet"), dict) else {}
    record = {"id": record_id, "ipAddress": data["address"], "status": data.get("status"), "hostname": name,
              "subnetId": subnet.get("id") or subnet_id}
    return AllocationResult(record)


def allocate_next(lifecycle, client, subnet_id, name, exclude=None):
    """Takes the lowest free address in the subnet for name; retries while OmniDDI reports ALLOCATION_BUSY."""
    body = {"subnet_id": int(subnet_id), "name": name}
    if exclude:
        body["exclude"] = [str(ipaddress.ip_address(str(item).strip())) for item in exclude]
    before = {row["id"] for row in find_by_name(client, subnet_id, name)}
    interval = BUSY_INTERVAL[0]
    for attempt in range(BUSY_ATTEMPTS):
        try:
            return _allocate_once(lifecycle, client, subnet_id, name, body, before)
        except APIError as err:
            if err.code != "ALLOCATION_BUSY" or attempt == BUSY_ATTEMPTS - 1:
                raise
            if not client.deadline.sleep(interval):
                raise
            interval = min(interval * 2, BUSY_INTERVAL[1])
    raise OmniDDIError("OmniDDI stayed busy allocating in subnet %s" % subnet_id)


def record_static(lifecycle, client, subnet_id, ip, name=None):
    """Records a specific address in the subnet as a static (Used) address."""
    body = {"subnet_id": int(subnet_id), "ip_address": str(ipaddress.ip_address(str(ip).strip()))}
    if name:
        body["hostname"] = name

    def recover():
        row = find_by_ip(client, subnet_id, ip)
        return row["id"] if row else None

    outcome = lifecycle.write(WriteSpec("POST", "/ipam/addresses", body, recover=recover))
    if outcome.recovered_id:
        return AllocationResult(fetch_address(client, outcome.recovered_id), outcome.warnings)
    data = outcome.result.data if outcome.result is not None else {}
    record = {"id": data.get("id"), "ipAddress": data.get("ip") or body["ip_address"], "status": data.get("status"),
              "hostname": data.get("hostname", name), "subnetId": data.get("subnet_id") or subnet_id}
    if not record["id"]:
        found = find_by_ip(client, subnet_id, ip)
        if found is None:
            raise OmniDDIError("OmniDDI accepted the address but it could not be found afterwards")
        record = found
    return AllocationResult(record)
