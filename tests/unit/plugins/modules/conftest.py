# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

import pytest

from ansible_collections.akamai_ddi.omniddi.tests.unit.plugins.modules.harness import FakeClient, ModuleRunner


@pytest.fixture
def fake_client():
    return FakeClient()


@pytest.fixture
def run_module(monkeypatch, fake_client):
    return ModuleRunner(monkeypatch, fake_client)
