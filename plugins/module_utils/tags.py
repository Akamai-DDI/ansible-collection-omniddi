# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI. All rights reserved.
"""Reads and writes OmniDDI tag values on taggable objects."""

from __future__ import annotations

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import (
    ConfigError,
    OmniDDIError,
    UnknownTagsError,
)

DEFINITIONS_QUERY = """query TagDefinitionsForType($objectType: TagObjectType!) {
  tagDefinitionsForType(objectType: $objectType) {
    id
    level
    name
    dataType
    multiValue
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


def check_tag_names(client, object_type, desired, object_id=None):
    """Fails before any write when a desired tag has no definition for the object type."""
    if not desired:
        return
    held = {row["name"] for row in own_tag_rows(client, object_type, object_id)} if object_id is not None else set()
    if all(name in held for name in desired):
        return
    definitions = client.query(DEFINITIONS_QUERY, {"objectType": object_type}).get("tagDefinitionsForType") or []
    known = held | {item["name"] for item in definitions}
    unknown = sorted(name for name in desired if name not in known)
    if unknown:
        raise UnknownTagsError(unknown)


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
    definitions = client.query(DEFINITIONS_QUERY, {"objectType": object_type}).get("tagDefinitionsForType") or []
    by_name = {item["name"]: item for item in definitions}
    by_row = {row["name"]: row for row in rows}
    unknown = [name for name in desired if name not in by_name and name not in by_row]
    if unknown:
        raise UnknownTagsError(unknown)
    for name in sorted(changes):
        source = by_row.get(name) or by_name[name]
        definition_id = source.get("definitionId") if name in by_row else source.get("id")
        body = {"object_type": object_type, "object_id": object_id, "level": source.get("level"),
                "definition_id": definition_id, "values": changes[name]}
        try:
            client.write("PUT", "/tags/values", body)
        except OmniDDIError as err:
            raise OmniDDIError('set tag "%s": %s' % (name, err))
    return changes
