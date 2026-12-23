# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0
"""Reads and writes OmniDDI tag values on taggable objects."""

from __future__ import annotations

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import (
    ConfigError,
    OmniDDIError,
    UnknownTagsError,
)
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.tag_rules import check_tag_values

DEFINITIONS_QUERY = """query TagDefinitionsForType($objectType: TagObjectType!) {
  tagDefinitionsForType(objectType: $objectType) {
    id
    level
    name
    dataType
    multiValue
    allowedValues
    minValue
    maxValue
    maxLength
    isRequired
    appliesTo
  }
}"""

VALUES_QUERY = """query TagValues($objectType: TagObjectType!, $objectId: BigInt!) {
  tagValues(objectType: $objectType, objectId: $objectId) {
    definitionId
    level
    name
    multiValue
    values
    origin
  }
}"""

OBJECT_TYPES = ("ACL", "DNS_RECORD", "DNS_SERVER_GROUP", "DNS_VIEW", "DNS_ZONE", "HOST_RESERVATION",
                "NETWORK_CONTAINER", "SHARED_NETWORK", "SUBNET")


def own_tag_rows(client, object_type, object_id):
    rows = client.query(VALUES_QUERY, {"objectType": object_type, "objectId": object_id}).get("tagValues") or []
    return [row for row in rows if row.get("origin") != "INHERITED" and row.get("name") != "@inherited"]


def read_tags(client, object_type, object_id):
    """Returns (tags, tags_list): single-value tags as strings, multi-value tags as lists."""
    tags = {}
    tags_list = {}
    for row in own_tag_rows(client, object_type, object_id):
        values = [str(value) for value in row.get("values") or []]
        if not values:
            continue
        if row.get("multiValue"):
            tags_list[row["name"]] = values
        else:
            tags[row["name"]] = values[0]
    return tags, tags_list


def _scalar(value):
    return isinstance(value, (str, int, float, bool))


def desired_tags(tags, tags_list):
    desired = {}
    for name, value in (tags or {}).items():
        if not _scalar(value):
            raise ConfigError('Tag "%s" in tags takes one value; use tags_list for several.' % name)
        desired[name] = [str(value)]
    for name, values in (tags_list or {}).items():
        if name in desired:
            raise ConfigError('Tag "%s" is set in both tags and tags_list.' % name)
        if values is not None and not isinstance(values, list):
            raise ConfigError('Tag "%s" in tags_list takes a list of values.' % name)
        if not all(_scalar(value) for value in values or []):
            raise ConfigError('Tag "%s" in tags_list holds a value that is not a string or number.' % name)
        desired[name] = [str(value) for value in values or []]
    return desired


def definitions_by_name(client, object_type):
    rows = client.query(DEFINITIONS_QUERY, {"objectType": object_type}).get("tagDefinitionsForType") or []
    return {item["name"]: item for item in rows}


def check_tags(client, object_type, desired, object_id=None, purge=False):
    """Fails before any write when a tag that would change is unknown or holds a value the server would refuse."""
    if desired is None:
        return
    held = held_values(own_tag_rows(client, object_type, object_id)) if object_id is not None else {}
    changes = plan_tag_changes(held, desired, purge)
    if not changes and all(name in held for name in desired):
        return
    definitions = definitions_by_name(client, object_type)
    unknown = sorted(name for name in desired if name not in definitions and name not in held)
    if unknown:
        raise UnknownTagsError(unknown)
    check_tag_values(definitions, changes, held, object_type)


def held_values(rows):
    return {row["name"]: [str(value) for value in row.get("values") or []] for row in rows}


def plan_tag_changes(held, desired, purge):
    changes = {}
    for name in sorted(desired):
        if held.get(name, []) != desired[name]:
            changes[name] = desired[name]
    if purge:
        for name in sorted(held):
            if name not in desired and held[name]:
                changes[name] = []
    return changes


def tag_changes(client, object_type, object_id, desired, purge=True):
    """Returns {name: new values} for every tag that would change; [] clears a tag."""
    if object_id is None:
        return dict(desired)
    return plan_tag_changes(held_values(own_tag_rows(client, object_type, object_id)), desired, purge)


def apply_tags(client, object_type, object_id, desired, purge=True):
    rows = own_tag_rows(client, object_type, object_id)
    changes = plan_tag_changes(held_values(rows), desired, purge)
    if not changes:
        return {}
    by_name = definitions_by_name(client, object_type)
    by_row = {row["name"]: row for row in rows}
    unknown = [name for name in desired if name not in by_name and name not in by_row]
    if unknown:
        raise UnknownTagsError(unknown)
    check_tag_values(by_name, changes, held_values(rows), object_type)
    applied = []
    for name in sorted(changes):
        source = by_row.get(name) or by_name[name]
        definition_id = source.get("definitionId") if name in by_row else source.get("id")
        body = {"object_type": object_type, "object_id": object_id, "level": source.get("level"),
                "definition_id": definition_id, "values": changes[name]}
        try:
            client.write("PUT", "/tags/values", body)
        except OmniDDIError as err:
            done = "; already applied: %s" % ", ".join(applied) if applied else ""
            raise OmniDDIError('set tag "%s": %s%s' % (name, err, done))
        applied.append(name)
    return changes
