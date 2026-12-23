# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0
"""Cleans server-supplied text before it reaches task output."""

from __future__ import annotations

import html
import re
import unicodedata

TEXT_LIMIT = 2048
LOG_LINES = 40

_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]")
_SCRIPT = re.compile(r"(?is)<(script|style)\b[^>]*>.*?</(?:script|style)>")
_TAG = re.compile(r"</?[A-Za-z!][^>]*>")
_BIDI = dict.fromkeys(list(range(0x202A, 0x202F)) + list(range(0x2066, 0x206A)) + [0x200E, 0x200F])
_SECRETS = (
    (re.compile(r"(ddi_(?:uk|ak)_)[A-Za-z0-9._-]+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]{8,}"), "Bearer [REDACTED]"),
    (re.compile(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"), "[REDACTED-JWT]"),
    (re.compile(r"(?i)([\"']?\b(?:password|passwd|secret|[a-z_]*token|api[_-]?key|private[_-]?key)[\"']?\s*[:=]\s*)"
                r"([\"']?)[^\s\"',;&]+"), r"\1\2[REDACTED]"),
    (re.compile(r"(?i)(\bsecret\s+)\"[^\"]*\""), r'\1"[REDACTED]"'),
)
_DROPPED_CATEGORIES = ("Cc", "Cf", "Zl", "Zp")


def redact(text):
    for pattern, replacement in _SECRETS:
        text = pattern.sub(replacement, text)
    return text


def _strip_markup(text):
    text = _ANSI.sub("", text)
    text = _SCRIPT.sub(" ", text)
    if _TAG.search(text):
        text = html.unescape(_TAG.sub(" ", text))
    return text.translate(_BIDI)


def _drop_controls(text, keep_newlines):
    out = []
    for char in text:
        if char in "\t\r" or (char == "\n" and not keep_newlines):
            out.append(" ")
        elif char == "\n" or unicodedata.category(char) not in _DROPPED_CATEGORIES:
            out.append(char)
    return "".join(out)


def _truncate_head(text, limit):
    data = text.encode("utf-8")
    if len(data) <= limit:
        return text
    return data[:limit].decode("utf-8", "ignore") + "..."


def _truncate_tail(text, limit):
    data = text.encode("utf-8")
    if len(data) <= limit:
        return text
    return "..." + data[-limit:].decode("utf-8", "ignore")


def to_text(value):
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return "" if value is None else str(value)


def sanitize_text(value):
    text = _drop_controls(_strip_markup(to_text(value)), keep_newlines=False)
    text = redact(re.sub(r"\s+", " ", text)).strip()
    return _truncate_head(text, TEXT_LIMIT)


def sanitize_logs(value):
    text = _drop_controls(_strip_markup(to_text(value)), keep_newlines=True)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = redact(text).strip()
    text = "\n".join(text.split("\n")[-LOG_LINES:])
    return _truncate_tail(text, TEXT_LIMIT)
