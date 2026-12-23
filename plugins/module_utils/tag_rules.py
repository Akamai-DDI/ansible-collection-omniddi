# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0
"""Checks tag values against their tag definitions the way the OmniDDI server does, before anything is written."""

from __future__ import annotations

import re
from datetime import date

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import InvalidTagValueError

BIGINT_MIN = -(2 ** 63)
BIGINT_MAX = 2 ** 63 - 1
INTEGER_TEXT_MAX = 32
DATE_PATTERN = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
DATE_MIN = date(1900, 1, 1)
DATE_MAX = date(2099, 12, 31)
SHOWN_MAX = 64
TEXT_MAX = 1024
BYTES_MAX = 1024
VALUES_PER_OBJECT_MAX = 1000
INHERITING_TYPES = frozenset(("NETWORK_CONTAINER", "SUBNET"))


def _shown(raw):
    return raw if len(raw) <= SHOWN_MAX else raw[:SHOWN_MAX] + "..."


def _bound(value):
    try:
        return None if value is None or isinstance(value, bool) else int(value)
    except (TypeError, ValueError):
        return None


def _integer_problem(definition, raw):
    text = raw.strip() if len(raw) <= INTEGER_TEXT_MAX else ""
    digits = text[1:] if text[:1] in ("+", "-") else text
    if not (digits.isascii() and digits.isdigit()):
        return "must be a whole number, not \"%s\"" % _shown(raw)
    number = int(text)
    low, high = _bound(definition.get("minValue")), _bound(definition.get("maxValue"))
    if (low is not None and number < low) or (high is not None and number > high):
        return "must be between %s and %s, not %s" % ("-" if low is None else low, "-" if high is None else high,
                                                      number)
    if not BIGINT_MIN <= number <= BIGINT_MAX:
        return "must be a whole number between %d and %d" % (BIGINT_MIN, BIGINT_MAX)
    return None


def _date_problem(raw, held):
    if raw in held:
        return None
    raw = raw.strip()
    if not DATE_PATTERN.match(raw):
        return "must be a date as YYYY-MM-DD, not \"%s\"" % _shown(raw)
    try:
        day = date.fromisoformat(raw)
    except ValueError:
        return "must be a real date; %s does not exist" % raw
    if not DATE_MIN <= day <= DATE_MAX:
        return "must be a date from %s to %s" % (DATE_MIN.isoformat(), DATE_MAX.isoformat())
    return None


def value_problem(definition, raw, held=()):
    """Returns why the server would refuse raw for this definition, or None when it would accept it."""
    if not raw.strip():
        return "cannot be empty"
    data_type = str(definition.get("dataType") or "").upper()
    if data_type == "INTEGER":
        return _integer_problem(definition, raw)
    if data_type == "DATE":
        return _date_problem(raw, held)
    if data_type == "LIST":
        allowed = definition.get("allowedValues") or []
        return None if raw in allowed else "must be one of %s, not \"%s\"" % (", ".join(allowed), _shown(raw))
    return _text_problem(definition, raw)


def _text_problem(definition, raw):
    if "\x00" in raw:
        return "must be valid text without NUL characters"
    limit = min(_bound(definition.get("maxLength")) or TEXT_MAX, TEXT_MAX)
    if len(raw) > limit:
        return "can be at most %d characters; this one has %d" % (limit, len(raw))
    size = len(raw.encode("utf-8", "surrogatepass"))
    if size > BYTES_MAX:
        return "can be at most %d bytes; this one is %d bytes" % (BYTES_MAX, size)
    return None


def _clear_problem(definition, object_type, held):
    applies = definition.get("appliesTo")
    if not definition.get("isRequired") or not held or object_type in INHERITING_TYPES:
        return None
    if applies is not None and object_type not in applies:
        return None
    return "is required, so its value cannot be cleared"


def check_tag_values(definitions, changes, held=None, object_type=None):
    """Raises InvalidTagValueError naming every refused value in changes ({name: values}); [] clears a tag."""
    held = held or {}
    problems = []
    for name in sorted(changes):
        values = changes[name]
        definition = definitions.get(name)
        if definition is None:
            continue
        if not values:
            problem = _clear_problem(definition, object_type, held.get(name))
            if problem:
                problems.append('tag "%s" %s' % (name, problem))
            continue
        if len(values) > VALUES_PER_OBJECT_MAX:
            problems.append('tag "%s" takes at most %d values on one object' % (name, VALUES_PER_OBJECT_MAX))
            continue
        if len(values) > 1 and not definition.get("multiValue"):
            problems.append('tag "%s" takes one value, not %d' % (name, len(values)))
            continue
        for raw in values:
            problem = value_problem(definition, raw, held.get(name, ()))
            if problem:
                problems.append('tag "%s": the value %s' % (name, problem))
    if problems:
        raise InvalidTagValueError("invalid tag value(s), nothing was changed: %s" % "; ".join(problems))
