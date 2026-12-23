#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

DOCUMENTATION = r"""
module: audit_log_info
short_description: Read the OmniDDI audit log
version_added: 3.3.0
description:
  - Returns OmniDDI audit log entries, newest first, so a playbook can confirm its changes were recorded.
  - The account needs the global C(read_audit_logs) permission.
options:
  days:
    description: Only return entries from the last this many days.
    type: int
    default: 1
  actor:
    description:
      - Only return entries whose recorded user name (the display name shown in the audit log) equals this, ignoring case.
      - Filtered after reading, so it scans at most 5000 entries within O(days).
      - Named O(actor) because O(username) is the account the module signs in with.
    type: str
  user_id:
    description: Only return entries made by this user id.
    type: int
  actions:
    description: Only return entries for these action codes, for example C(create_zone) or C(create_record).
    type: list
    elements: str
  resource_types:
    description: Only return entries for these resource types.
    type: list
    elements: str
  success:
    description: Only return successful (V(true)) or failed (V(false)) actions.
    type: bool
  limit:
    description: Maximum number of entries to return.
    type: int
    default: 100
extends_documentation_fragment:
  - akamai_ddi.omniddi.connection
attributes:
  check_mode:
    description: Can run in check mode and return the same result.
    support: full
author:
  - Akamai-DDI OmniDDI Team (@Akamai-DDI)
"""

EXAMPLES = r"""
- name: Confirm the automation account's zone changes were audited today
  akamai_ddi.omniddi.audit_log_info:
    actor: automation@example.com
    actions: [create_zone, update_zone]
  register: audit

- name: Fail when nothing was recorded
  ansible.builtin.assert:
    that: audit.entries | length > 0
"""

RETURN = r"""
entries:
  description: Matching audit log entries, newest first.
  returned: always
  type: list
  elements: dict
  contains:
    id:
      description: Audit entry id.
      type: int
    action:
      description: Action code.
      type: str
    username:
      description: User who performed the action.
      type: str
    user_id:
      description: Id of that user.
      type: int
    timestamp:
      description: When the action happened.
      type: str
    success:
      description: Whether the action succeeded.
      type: bool
    resource_type:
      description: Type of the object acted on.
      type: str
    resource_id:
      description: Id of the object acted on.
      type: str
    resource_name:
      description: Display name of the object acted on.
      type: str
    event_type:
      description: High-level event type such as Created, Updated or Deleted.
      type: str
    description:
      description: Human-readable description.
      type: str
total:
  description: Number of entries that matched the server-side filters, before O(actor) and O(limit) were applied.
  returned: always
  type: int
"""

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.common import OmniDDIModule

AUDIT_QUERY = """query AuditLogs($pagination: PaginationInput, $userId: Int, $action: [String!],
    $resourceType: [String!], $success: Boolean, $days: Int) {
  auditLogsPaginated(pagination: $pagination, userId: $userId, action: $action, resourceType: $resourceType,
      success: $success, days: $days) {
    items {
      id action userId username timestamp success resourceId resourceType resourceName eventType description
    }
    total
    hasMore
  }
}"""

PAGE_SIZE = 100
MAX_PAGES = 50


def to_entry(item):
    return {
        "id": item.get("id"),
        "action": item.get("action"),
        "username": item.get("username"),
        "user_id": item.get("userId"),
        "timestamp": item.get("timestamp"),
        "success": item.get("success"),
        "resource_type": item.get("resourceType"),
        "resource_id": item.get("resourceId"),
        "resource_name": item.get("resourceName"),
        "event_type": item.get("eventType"),
        "description": item.get("description"),
    }


def read_audit(client, params, warn=None):
    variables = {"userId": params.get("user_id"), "action": params.get("actions"),
                 "resourceType": params.get("resource_types"), "success": params.get("success"),
                 "days": params["days"]}
    wanted_user = (params.get("actor") or "").lower()
    entries = []
    total = 0
    for page in range(MAX_PAGES):
        variables["pagination"] = {"limit": PAGE_SIZE, "offset": page * PAGE_SIZE, "sortBy": "timestamp",
                                   "sortOrder": "desc"}
        data = client.query(AUDIT_QUERY, variables).get("auditLogsPaginated") or {}
        items = data.get("items") or []
        total = data.get("total") or 0
        for item in items:
            if not wanted_user or str(item.get("username") or "").lower() == wanted_user:
                entries.append(to_entry(item))
        if len(entries) >= params["limit"] or not items or not data.get("hasMore"):
            break
    else:
        if warn and data.get("hasMore"):
            warn("Stopped after reading %d audit entries; narrow days, actions or resource_types to see older matches."
                 % (MAX_PAGES * PAGE_SIZE))
    return entries[:params["limit"]], total


def main():
    module = OmniDDIModule(
        argument_spec=dict(
            days=dict(type="int", default=1),
            actor=dict(type="str"),
            user_id=dict(type="int"),
            actions=dict(type="list", elements="str"),
            resource_types=dict(type="list", elements="str"),
            success=dict(type="bool"),
            limit=dict(type="int", default=100),
        ),
    )
    if module.params["limit"] < 1 or module.params["days"] < 1:
        module.fail("limit and days must be positive integers")
    entries, total = module.run(lambda: read_audit(module.client, module.params, module.warn))
    module.exit(changed=False, entries=entries, total=total)


if __name__ == "__main__":
    main()
