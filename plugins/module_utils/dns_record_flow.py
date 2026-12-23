# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0
"""Create, update, reactivate and delete steps of the dns_record module."""

from __future__ import annotations

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.client import RECENT_APPLIED_WINDOW
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.dns import (
    find_record,
    record_by_id,
    record_to_result,
    resolve_zone,
)
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.dns_records import (
    MULTI_VALUE_TYPES,
    config_body,
    create_body,
    create_match,
    is_inactive_conflict,
    normalize_record_name,
    rdata,
    record_fqdn,
    record_id_match,
    record_type,
    removal_body,
    same_number,
    unwrap_tokens,
    update_body,
    validate_record,
)
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import (
    APIError,
    ConfigError,
    NotFoundError,
    OmniDDIError,
    is_duplicate,
)
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.lifecycle import WriteSpec, exists_by
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.tags import apply_tags, check_tags, desired_tags, tag_changes

OBJECT_TYPE = "DNS_RECORD"
RECORDS_PATH = "/records/"
RECORD_PATH = "/records/%s"
ACTION_CREATE = "create_record"
ACTION_UPDATE = "update_record"
ACTION_DELETE = "delete_record"


def merge_tags(tags, changes):
    merged = dict(tags or {})
    for name, values in (changes or {}).items():
        if values:
            merged[name] = values[0] if len(values) == 1 else values
        else:
            merged.pop(name, None)
    return merged


class RecordFlow:
    def __init__(self, module):
        self.module = module
        self.params = module.params
        self.client = module.client
        self.rtype = record_type(self.params["type"]) if self.params.get("type") else None
        self.zone_id = None
        self.zone_name = None
        self.name = None

    def run(self):
        if self.params.get("id") is None and not (self.params.get("name") is not None and self.rtype):
            raise ConfigError("name and type are required unless id is set.")
        current = self.locate()
        if self.params["state"] == "absent":
            return self.absent(current)
        return self.present(current)

    def locate(self):
        params = self.params
        absent = params["state"] == "absent"
        if params.get("id") is not None:
            dto = record_by_id(self.client, params["id"])
            if dto is None:
                if absent:
                    return None
                raise NotFoundError("No active DNS record has id %s." % params["id"])
            held = str(dto.get("type") or "").upper()
            if self.rtype and self.rtype != held:
                raise ConfigError("type cannot be changed on an existing record set (%s -> %s); delete it and create "
                                  "it again." % (held, self.rtype))
            self.rtype, self.zone_id, self.zone_name = held, dto.get("zoneId"), dto.get("zoneName")
            self.name = normalize_record_name(params["name"], self.zone_name) if params.get("name") else None
            return dto
        try:
            zone = resolve_zone(self.client, params.get("zone"), params.get("zone_id"), params.get("view"))
        except NotFoundError:
            if absent:
                return None
            raise
        self.zone_id, self.zone_name = zone["id"], zone.get("name")
        self.name = normalize_record_name(params["name"], self.zone_name)
        return find_record(self.client, self.zone_id, self.name, self.rtype)

    def wanted_tags(self):
        if self.params.get("tags") is None and self.params.get("tags_list") is None:
            return None
        return desired_tags(self.params.get("tags"), self.params.get("tags_list"))

    def present(self, current):
        validate_record(self.params, self.rtype, require_form=current is None)
        wanted = self.wanted_tags()
        purge = self.params.get("purge_tags", True)
        before = record_to_result(current) if current else {}
        record_id = current["id"] if current else None
        check_tags(self.client, OBJECT_TYPE, wanted, record_id, purge)
        if current is None:
            body = create_body(self.params, self.rtype, self.zone_id, self.name)
        else:
            body = update_body(self.params, self.rtype, self.name, current)
        if self.module.check_mode:
            plan = tag_changes(self.client, OBJECT_TYPE, record_id, wanted, purge) if wanted is not None else {}
            changed = current is None or bool(body or plan)
            return self.result(changed, before, self.predict(before, body, plan), record_id)
        if current is None:
            record_id = self.create(body)
        elif body:
            self.update(record_id, body)
        changed = current is None or bool(body)
        if wanted is not None:
            changed = bool(apply_tags(self.client, OBJECT_TYPE, record_id, wanted, purge)) or changed
        final = self.settle(record_id)
        return self.result(changed, before, record_to_result(final) if final else {}, record_id)

    def absent(self, current):
        if current is None:
            return self.result(False, {}, {}, None)
        before = record_to_result(current)
        record_id = current["id"]
        if self.params.get("values") and self.rtype in MULTI_VALUE_TYPES:
            body = removal_body(self.rtype, self.params["values"], current)
            if body is None:
                return self.result(False, before, before, record_id)
            if body:
                if self.module.check_mode:
                    return self.result(True, before, self.predict(before, body, {}), record_id)
                self.update(record_id, body)
                final = record_by_id(self.client, record_id)
                return self.result(True, before, record_to_result(final) if final else {}, record_id)
        if self.module.check_mode:
            return self.result(True, before, {}, None)
        lifecycle = self.module.lifecycle()
        spec = WriteSpec("DELETE", RECORD_PATH % record_id, action_type=ACTION_DELETE,
                         match=record_id_match(record_id))
        self.warn_all(lifecycle.delete(spec, exists_by(lambda: record_by_id(self.client, record_id))))
        return self.result(True, before, {}, None)

    def result(self, changed, before, after, record_id):
        result = dict(changed=changed, diff={"before": before, "after": after}, record=after)
        if record_id is not None:
            result["id"] = record_id
        return result

    def predict(self, before, body, tag_plan):
        after = dict(before) if before else {"zone_id": self.zone_id, "zone": self.zone_name, "type": self.rtype,
                                             "name": self.name, "tags": {}}
        after["name"] = body.get("name", after["name"])
        after["fqdn"] = record_fqdn(after["name"], self.zone_name)
        for field in ("ttl", "record_set_ordering"):
            if field in body:
                after[field] = body[field]
        if "data" in body:
            tokens = unwrap_tokens(body["data"])
            flags = body.get("enabled_flags") or [True] * len(tokens)
            after["data"] = body["data"]
            after["rdata"] = [rdata(self.rtype, token) for token in tokens]
            after["disabled_values"] = [value for value, flag in zip(after["rdata"], flags) if not flag]
        if tag_plan:
            after["tags"] = merge_tags(after.get("tags"), tag_plan)
        return after

    def warn_all(self, outcome):
        for warning in getattr(outcome, "warnings", None) or []:
            self.module.warn(warning)

    def find_id(self, active=True):
        found = find_record(self.client, self.zone_id, self.name, self.rtype, active)
        return found["id"] if found else None

    def put(self, lifecycle, record_id, body):
        outcome = lifecycle.write(WriteSpec("PUT", RECORD_PATH % record_id, body, ACTION_UPDATE,
                                            record_id_match(record_id)))
        self.warn_all(outcome)
        lifecycle.converge(outcome)

    def update(self, record_id, body):
        self.put(self.module.lifecycle(), record_id, body)

    def create(self, body):
        lifecycle = self.module.lifecycle()
        spec = WriteSpec("POST", RECORDS_PATH, body, ACTION_CREATE, create_match(self.zone_id, self.name, self.rtype),
                         recover=self.find_id)
        try:
            outcome = lifecycle.write(spec)
        except APIError as err:
            record_id = self.adopt_after(lifecycle, err)
            if record_id is None:
                raise
            return record_id
        self.warn_all(outcome)
        if outcome.result is not None:
            outcome.result.require_correlation_id()
        record_id = outcome.resolve_id(self.find_id, "record_id")
        lifecycle.converge(outcome)
        return record_id

    def adopt_after(self, lifecycle, err):
        """Recovers a refused create: reactivates an inactive record set, or finishes an approved reactivation."""
        if is_inactive_conflict(err, self.rtype):
            record_id = self.find_id(active=False)
            if record_id is None:
                return None
            self.put(lifecycle, record_id, {"is_active": True})
            self.module.warn("Reactivated an inactive DNS record (id %s) instead of creating a new one." % record_id)
        elif is_duplicate(err):
            record_id = self.find_id(active=True)
            if record_id is None or not self.approved_reactivation(record_id):
                return None
        else:
            return None
        self.put(lifecycle, record_id, config_body(self.params, self.rtype, self.name))
        return record_id

    def approved_reactivation(self, record_id):
        def match(details):
            return same_number(details.get("record_id"), record_id) and details.get("is_active") is True
        try:
            return self.client.find_recently_applied(ACTION_UPDATE, RECENT_APPLIED_WINDOW, match) is not None
        except OmniDDIError:
            return False

    def settle(self, record_id):
        dto = record_by_id(self.client, record_id, include_inactive=True)
        if dto is not None and dto.get("isActive") is False:
            self.update(record_id, {"is_active": True})
            self.module.warn("Reactivated DNS record %s, which a zone sync had retired." % record_id)
            dto = record_by_id(self.client, record_id, include_inactive=True)
        return dto
