# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0
"""Create, update and delete steps of the dns_zone module."""

from __future__ import annotations

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.dns import (
    count_user_records,
    find_zones,
    resolve_view_id,
    zone_by_id,
)
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.dns_record_flow import merge_tags
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.dns_zones import (
    create_body,
    expected_name,
    replace_conflicts,
    same_cidr,
    update_body,
    validate_zone,
    zone_create_match,
    zone_delete_match,
    zone_to_result,
    zone_update_match,
)
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import ConfigError, NotFoundError
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.lifecycle import WriteSpec, exists_by
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.tags import apply_tags, check_tags, desired_tags, tag_changes

OBJECT_TYPE = "DNS_ZONE"
ZONES_PATH = "/zones/"
ZONE_PATH = "/zones/%s"


class ZoneFlow:
    def __init__(self, module):
        self.module = module
        self.params = module.params
        self.client = module.client
        self.view_id = None

    def run(self):
        current = self.locate()
        if self.params["state"] == "absent":
            return self.absent(current)
        return self.present(current)

    def locate(self):
        params = self.params
        absent = params["state"] == "absent"
        try:
            if params.get("view") is not None or params.get("view_id") is not None:
                self.view_id = resolve_view_id(self.client, params.get("view"), params.get("view_id"))
        except NotFoundError:
            if absent:
                return None
            raise
        if params.get("id") is not None:
            dto = zone_by_id(self.client, params["id"])
            if dto is None and not absent:
                raise NotFoundError("No DNS zone has id %s." % params["id"])
            return dto
        if self.view_id is None:
            raise ConfigError("view or view_id is required unless id is set.")
        return self.find(expected_name(params))

    def find(self, name_key):
        if name_key:
            found = find_zones(self.client, name_key, self.view_id)
            return found[0] if found else None
        cidr = self.params.get("cidr")
        if not cidr:
            raise ConfigError("name is required, except for a Reverse zone that sets protocol and cidr.")
        for dto in find_zones(self.client, None, self.view_id):
            if zone_to_result(dto).get("cidr") and same_cidr(zone_to_result(dto)["cidr"], cidr):
                return dto
        return None

    def find_id(self):
        found = self.find(expected_name(self.params))
        return found["id"] if found else None

    def wanted_tags(self):
        if self.params.get("tags") is None and self.params.get("tags_list") is None:
            return None
        return desired_tags(self.params.get("tags"), self.params.get("tags_list"))

    def present(self, current):
        params = self.params
        wanted = self.wanted_tags()
        purge = params.get("purge_tags", True)
        before = zone_to_result(current) if current else {}
        zone_id = current["id"] if current else None
        check_tags(self.client, OBJECT_TYPE, wanted, zone_id, purge)
        if current is None:
            zone_type = params.get("zone_type") or "Primary"
            validate_zone(params, zone_type)
            body = create_body(params, self.view_id, zone_type, params.get("network_scope") or "Internal")
        else:
            conflicts = replace_conflicts(params, before, self.view_id)
            if conflicts:
                raise ConfigError("These options cannot be changed on an existing zone: %s. Delete the zone and "
                                  "create it again to change them." % "; ".join(conflicts))
            validate_zone(params, params.get("zone_type") or before.get("zone_type"), creating=False)
            body = update_body(params, before)
        if self.module.check_mode:
            plan = tag_changes(self.client, OBJECT_TYPE, zone_id, wanted, purge) if wanted is not None else {}
            changed = current is None or bool(body or plan)
            return self.result(changed, before, self.predict(before, body, plan), zone_id)
        if current is None:
            zone_id = self.create(body)
        elif body:
            self.write(WriteSpec("PUT", ZONE_PATH % zone_id, body, "update_zone", zone_update_match(zone_id)))
        changed = current is None or bool(body)
        if wanted is not None:
            changed = bool(apply_tags(self.client, OBJECT_TYPE, zone_id, wanted, purge)) or changed
        final = zone_by_id(self.client, zone_id)
        return self.result(changed, before, zone_to_result(final) if final else {}, zone_id)

    def write(self, spec):
        lifecycle = self.module.lifecycle()
        outcome = lifecycle.write(spec)
        for warning in outcome.warnings:
            self.module.warn(warning)
        if spec.op == "create" and outcome.result is not None:
            outcome.result.require_correlation_id()
        zone_id = outcome.resolve_id(self.find_id, "zone_id") if spec.op == "create" else None
        lifecycle.converge(outcome)
        return zone_id

    def create(self, body):
        name_key = expected_name(self.params)
        return self.write(WriteSpec("POST", ZONES_PATH, body, "create_zone",
                                    zone_create_match(self.view_id, name_key, self.params.get("cidr")),
                                    recover=self.find_id))

    def absent(self, current):
        if current is None:
            return self.result(False, {}, {}, None)
        before = zone_to_result(current)
        zone_id = current["id"]
        if not self.params.get("force"):
            count = count_user_records(self.client, zone_id)
            if count:
                raise ConfigError("Zone %s still has %d record(s) that were not created automatically and would be "
                                  "deleted with it. Remove them first, or set force=true." % (before["name"], count))
        if self.module.check_mode:
            return self.result(True, before, {}, None)
        lifecycle = self.module.lifecycle()
        spec = WriteSpec("DELETE", ZONE_PATH % zone_id, action_type="delete_zone", match=zone_delete_match(zone_id))
        outcome = lifecycle.delete(spec, exists_by(lambda: zone_by_id(self.client, zone_id)))
        for warning in getattr(outcome, "warnings", None) or []:
            self.module.warn(warning)
        return self.result(True, before, {}, None)

    def result(self, changed, before, after, zone_id):
        result = dict(changed=changed, diff={"before": before, "after": after}, zone=after)
        if zone_id is not None:
            result["id"] = zone_id
        return result

    def predict(self, before, body, tag_plan):
        after = dict(before) if before else {"view_id": self.view_id, "name": expected_name(self.params),
                                             "tags": {}}
        for field, value in body.items():
            if field == "primary_servers":
                value = [{"ip": item["ip"], "port": item["port"], "tsig_key_id": item.get("tsig_key_id")}
                         for item in value]
            if field not in ("view_id", "zone_acl_id"):
                after[field] = value
        if tag_plan:
            after["tags"] = merge_tags(after.get("tags"), tag_plan)
        return after
