# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

import pytest

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import (
    APIError,
    ApprovalRequiredError,
    PendingChangeError,
    TransportError,
)
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.lifecycle import (
    Lifecycle,
    WriteSpec,
    payload_agrees,
    values_agree,
)
from ansible_collections.akamai_ddi.omniddi.tests.unit.plugins.modules.harness import FakeClient


@pytest.mark.parametrize("have, want", [
    ("Example.COM.", "example.com"),
    ("2001:DB8::1", "2001:db8:0:0::1"),
    ("AA-BB-CC-DD-EE-FF", "aa:bb:cc:dd:ee:ff"),
    (300, 300.0),
    (["b", "a"], ["a", "b"]),
    (None, "anything"),
])
def test_values_agree_after_normalisation(have, want):
    assert values_agree(have, want)


@pytest.mark.parametrize("have, want", [("a", "b"), (["a"], ["a", "b"]), ("1000", "1e3"), (True, 1)])
def test_values_disagree(have, want):
    assert not values_agree(have, want)


def test_payload_agrees_ignores_keys_missing_from_details():
    assert payload_agrees({"name": "www", "zone_id": 1}, {"name": "WWW.", "zone_id": 1, "ttl": 300})
    assert not payload_agrees({"name": "www"}, {"name": "mail"})


def test_approval_required_fails_in_fail_mode_and_waits_in_wait_mode():
    client = FakeClient()
    client.on_write("POST", "/zones/", ApprovalRequiredError(12, "submitted"))
    spec = WriteSpec("POST", "/zones/", {"name": "a"})
    with pytest.raises(ApprovalRequiredError):
        Lifecycle(client, "fail").write(spec)
    warnings = []
    outcome = Lifecycle(client, "wait", warnings.append).write(spec)
    assert outcome.approval_request_id == 12
    assert ("await_approval", 12) in client.calls
    assert warnings
    assert client.accepted_writes == [{"approval_request_id": 12, "status": "applied"}]


def test_pending_update_is_a_conflict():
    client = FakeClient()
    client.find_pending_requests = lambda action, match: [{"id": 77}]
    spec = WriteSpec("PUT", "/zones/1", {"ttl": 60}, action_type="update_zone", match=lambda details: True)
    with pytest.raises(PendingChangeError) as caught:
        Lifecycle(client, "wait").write(spec)
    assert caught.value.request_id == 77
    assert client.writes_made() == []


def test_recently_applied_create_is_adopted_without_writing():
    client = FakeClient()
    client.find_recently_applied = lambda action, within, match: {"id": 5}
    spec = WriteSpec("POST", "/zones/", {"name": "a"}, action_type="create_zone", match=lambda details: True,
                     recover=lambda: 31)
    outcome = Lifecycle(client).write(spec)
    assert outcome.recovered_id == 31 and outcome.adopted
    assert client.writes_made() == []


def test_ambiguous_create_failure_recovers_existing_object():
    client = FakeClient()
    client.on_write("POST", "/zones/", TransportError("connection reset"))
    spec = WriteSpec("POST", "/zones/", {"name": "a"}, recover=lambda: 8)
    outcome = Lifecycle(client).write(spec)
    assert outcome.recovered_id == 8 and outcome.warnings
    assert client.accepted_writes == [{"method": "POST", "path": "/zones/", "recovered_id": 8}]


def test_duplicate_recovers_only_when_enabled():
    client = FakeClient()
    client.on_write("POST", "/records/", APIError(409, "POST", "/records/", "already exists"))
    with pytest.raises(APIError):
        Lifecycle(client).write(WriteSpec("POST", "/records/", {}, recover=lambda: 3))
    outcome = Lifecycle(client).write(WriteSpec("POST", "/records/", {}, recover=lambda: 3, recover_on_duplicate=True))
    assert outcome.recovered_id == 3


def test_delete_of_missing_object_is_quiet():
    client = FakeClient()
    client.on_write("DELETE", "/zones/1", APIError(404, "DELETE", "/zones/1", "Zone not found", structured=True))
    assert Lifecycle(client).delete(WriteSpec("DELETE", "/zones/1"), exists=lambda: False) is None
