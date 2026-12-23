# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

import sys

import pytest

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader

CONNECTION = {"endpoint": "https://omniddi.test", "username": "automation@example.test", "password": "test-only"}


def load(name, monkeypatch):
    plugin = lookup_loader.get("akamai_ddi.omniddi.%s" % name)
    module = sys.modules[type(plugin).__module__]
    monkeypatch.setattr(module, "client_from_options", lambda get_option: object())
    return plugin, module


def test_next_free_ip_excludes_earlier_answers_across_terms(monkeypatch):
    plugin, module = load("next_free_ip", monkeypatch)
    seen = []

    def fake(client, subnet, count=1, exclude=None):
        seen.append(list(exclude))
        return ["10.0.0.%d" % (len(exclude) + offset) for offset in range(1, count + 1)]

    monkeypatch.setattr(module, "next_free_ips", fake)
    result = plugin.run(["10.0.0.0/24", "10.0.0.0/24"], count=2, exclude=["10.0.0.200"], **CONNECTION)
    assert result == ["10.0.0.2", "10.0.0.3", "10.0.0.4", "10.0.0.5"]
    assert seen == [["10.0.0.200"], ["10.0.0.200", "10.0.0.2", "10.0.0.3"]]
    assert len(set(result)) == len(result)


def test_next_free_ip_fails_when_subnet_is_full(monkeypatch):
    plugin, module = load("next_free_ip", monkeypatch)
    monkeypatch.setattr(module, "next_free_ips", lambda client, subnet, count=1, exclude=None: [])
    with pytest.raises(AnsibleError, match="fewer than 1 free"):
        plugin.run(["10.0.0.0/30"], **CONNECTION)


def test_next_free_ip_rejects_zero_count(monkeypatch):
    plugin = load("next_free_ip", monkeypatch)[0]
    with pytest.raises(AnsibleError, match="at least 1"):
        plugin.run(["10.0.0.0/24"], count=0, **CONNECTION)


def test_next_free_subnet_keeps_blocks_distinct_across_terms(monkeypatch):
    plugin, module = load("next_free_subnet", monkeypatch)
    calls = []

    def fake(client, container, prefix_length, count=1, exclude=None):
        calls.append((container, prefix_length, list(exclude)))
        return ["10.%d.0.0/24" % (len(exclude) + offset) for offset in range(count)]

    monkeypatch.setattr(module, "next_free_subnets", fake)
    result = plugin.run(["10.0.0.0/8", "10.0.0.0/8"], prefix_length=24, count=2, **CONNECTION)
    assert result == ["10.0.0.0/24", "10.1.0.0/24", "10.2.0.0/24", "10.3.0.0/24"]
    assert calls[1][2] == ["10.0.0.0/24", "10.1.0.0/24"]


def test_next_free_subnet_fails_when_container_is_full(monkeypatch):
    plugin, module = load("next_free_subnet", monkeypatch)
    monkeypatch.setattr(module, "next_free_subnets", lambda *args, **kwargs: ["10.0.0.0/24"])
    with pytest.raises(AnsibleError, match="fewer than 2 free /24"):
        plugin.run(["10.0.0.0/23"], prefix_length=24, count=2, **CONNECTION)
