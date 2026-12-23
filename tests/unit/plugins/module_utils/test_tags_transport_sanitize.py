# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

import re

import pytest

from urllib.request import ProxyHandler

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.common import config_from_params
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import (
    ConfigError,
    InvalidTagValueError,
    OmniDDIError,
    UnknownTagsError,
)
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.sanitize import sanitize_logs, sanitize_text
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.tags import (
    apply_tags,
    check_tags,
    desired_tags,
    plan_tag_changes,
    read_tags,
)
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.transport import (
    Config,
    Transport,
    backoff_delay,
    retry_after_seconds,
    retry_transient,
)
from ansible_collections.akamai_ddi.omniddi.tests.unit.plugins.module_utils.fakes import response
from ansible_collections.akamai_ddi.omniddi.tests.unit.plugins.modules.harness import FakeClient

ROWS = {"tagValues": [
    {"definitionId": 1, "level": "SPACE", "name": "Environment", "multiValue": False, "values": ["dev"],
     "origin": "OWN"},
    {"definitionId": 2, "level": "SPACE", "name": "Owner", "multiValue": True, "values": ["a", "b"], "origin": "OWN"},
    {"definitionId": 3, "level": "SPACE", "name": "Site", "multiValue": False, "values": ["ams"],
     "origin": "INHERITED"},
]}
DEFINITIONS = {"tagDefinitionsForType": [
    {"id": 1, "level": "SPACE", "name": "Environment", "dataType": "STRING", "multiValue": False},
    {"id": 2, "level": "SPACE", "name": "Owner", "dataType": "LIST", "multiValue": True,
     "allowedValues": ["a", "b", "me", "ops"]},
    {"id": 4, "level": "SPACE", "name": "Application", "dataType": "STRING", "multiValue": False},
]}


def test_read_tags_splits_single_and_multi_and_drops_inherited():
    client = FakeClient()
    client.on_query("TagValues", ROWS)
    assert read_tags(client, "DNS_ZONE", 5) == ({"Environment": "dev"}, {"Owner": ["a", "b"]})


def test_desired_tags_rejects_name_in_both_maps():
    assert desired_tags({"A": 1}, {"B": ["x", "y"]}) == {"A": ["1"], "B": ["x", "y"]}
    with pytest.raises(ConfigError):
        desired_tags({"A": "x"}, {"A": ["y"]})


def test_plan_purges_only_when_asked():
    held = {"Environment": ["dev"], "Owner": ["a"]}
    assert plan_tag_changes(held, {"Environment": ["prod"]}, purge=True) == {"Environment": ["prod"], "Owner": []}
    assert plan_tag_changes(held, {"Environment": ["prod"]}, purge=False) == {"Environment": ["prod"]}
    assert plan_tag_changes(held, {"Environment": ["dev"], "Owner": ["a"]}, purge=True) == {}


def test_apply_tags_writes_changes_with_definition_ids():
    client = FakeClient()
    client.on_query("TagValues", ROWS)
    client.on_query("TagDefinitionsForType", DEFINITIONS)
    client.on_write("PUT", "/tags/values", {"values": []})
    changes = apply_tags(client, "DNS_ZONE", 5, {"Environment": ["prod"], "Application": ["web"]})
    assert changes == {"Application": ["web"], "Environment": ["prod"], "Owner": []}
    bodies = [call[3] for call in client.writes_made("PUT")]
    assert bodies[0] == {"object_type": "DNS_ZONE", "object_id": 5, "level": "SPACE", "definition_id": 4,
                         "values": ["web"]}
    assert [body["definition_id"] for body in bodies] == [4, 1, 2]


def test_apply_tags_refuses_unknown_definitions_before_writing():
    client = FakeClient()
    client.on_query("TagValues", ROWS)
    client.on_query("TagDefinitionsForType", DEFINITIONS)
    with pytest.raises(UnknownTagsError, match="Missing"):
        apply_tags(client, "DNS_ZONE", 5, {"Missing": ["x"]})
    assert client.writes_made() == []


def test_retry_rules_and_backoff():
    assert retry_transient(response(503), None)
    assert retry_transient(response(429), None)
    assert not retry_transient(response(501), None)
    assert not retry_transient(response(404), None)
    assert backoff_delay(0, rand=lambda: 0) == 0.5
    assert backoff_delay(10, rand=lambda: 1) == 10.0
    assert backoff_delay(0, retry_after=100, rand=lambda: 0) == 30.0
    assert retry_after_seconds("7") == 7.0
    assert retry_after_seconds("Wed, 21 Oct 2015 07:28:00 GMT", now=1445412480 - 10) == 10.0


@pytest.mark.parametrize("overrides, message", [
    ({"endpoint": "ftp://x"}, "absolute http or https"),
    ({"endpoint": "http://omniddi.example.com"}, "https"),
    ({"endpoint": "https://x?a=1"}, "query string"),
    ({"username": "user\n"}, "whitespace"),
    ({"password": ""}, "password is required"),
    ({"network_space_id": 0}, "positive integer"),
    ({"client_cert_pem": "x"}, "set together"),
    ({"endpoint": "http://127.0.0.1:8000", "proxy_url": "http://proxy.test:3128"}, "clear text"),
])
def test_config_validation(overrides, message):
    values = dict(endpoint="https://omniddi.test", username="u@example.test", password="test-only")
    values.update(overrides)
    with pytest.raises(ConfigError, match=message):
        Config(**values).validate()
    Config(endpoint="http://127.0.0.1:8000", username="u", password="p").validate()


def test_sanitize_strips_markup_and_redacts_tokens():
    text = sanitize_text("<html><script>x()</script><b>Bad</b> \x1b[31mBearer abcdefghijkl</html>")
    assert text == "Bad Bearer [REDACTED]"
    assert "[REDACTED-JWT]" in sanitize_text("token eyJhbGc.eyJzdWIi.sig-part")
    logs = sanitize_logs("\n".join("line %d" % i for i in range(100)))
    assert logs.startswith("line 60") and logs.endswith("line 99")


@pytest.mark.parametrize("raw, leaked", [
    ("refresh_token=abc123def; Path=/", "abc123def"),
    ('{"password": "hunter2x"}', "hunter2x"),
    ('key k { algorithm hmac-sha256; secret "c2VjcmV0"; };', "c2VjcmV0"),
    ("api_key: XYZ987", "XYZ987"),
])
def test_sanitize_redacts_key_value_secrets(raw, leaked):
    assert leaked not in sanitize_text(raw)


def test_sanitize_drops_c1_controls_and_line_separators():
    assert sanitize_text("a\u009b31mb\u2028c\u200bd") == "a31mbcd"


@pytest.mark.parametrize("tags, tags_list, message", [
    ({"Env": ["a", "b"]}, None, "takes one value"),
    ({"Env": None}, None, "takes one value"),
    (None, {"Owners": "alice"}, "takes a list"),
    (None, {"Owners": [{"a": 1}]}, "not a string or number"),
])
def test_desired_tags_rejects_wrong_value_shapes(tags, tags_list, message):
    with pytest.raises(ConfigError, match=message):
        desired_tags(tags, tags_list)


def test_check_tags_skips_definitions_when_nothing_would_change():
    client = FakeClient()
    client.on_query("TagValues", ROWS)
    check_tags(client, "DNS_ZONE", {"Environment": ["dev"], "Owner": ["a", "b"]}, object_id=5)
    assert [call[1] for call in client.calls] == ["TagValues"]


def test_check_tags_refuses_unknown_names_for_new_objects():
    client = FakeClient()
    client.on_query("TagDefinitionsForType", DEFINITIONS)
    with pytest.raises(UnknownTagsError, match="Typo"):
        check_tags(client, "DNS_ZONE", {"Typo": ["x"]})


def test_check_tags_refuses_an_unknown_name_even_with_an_empty_list():
    client = FakeClient()
    client.on_query("TagDefinitionsForType", DEFINITIONS)
    with pytest.raises(UnknownTagsError, match="Typo"):
        check_tags(client, "SUBNET", {"Typo": []})


TYPED = {"tagDefinitionsForType": [
    {"id": 1, "level": "SPACE", "name": "qa-env", "dataType": "STRING", "multiValue": False, "maxLength": 8},
    {"id": 2, "level": "SPACE", "name": "qa-num", "dataType": "INTEGER", "multiValue": False, "minValue": "1",
     "maxValue": 100},
    {"id": 3, "level": "SPACE", "name": "qa-day", "dataType": "DATE", "multiValue": False},
    {"id": 4, "level": "SPACE", "name": "qa-app", "dataType": "LIST", "multiValue": True, "allowedValues": ["web"]},
    {"id": 5, "level": "SPACE", "name": "qa-owner", "dataType": "STRING", "multiValue": True, "isRequired": True,
     "appliesTo": ["DNS_RECORD", "SUBNET"]},
]}
HELD = {"tagValues": [
    {"definitionId": 1, "level": "SPACE", "name": "qa-env", "multiValue": False, "values": ["prod"], "origin": "OWN"},
    {"definitionId": 2, "level": "SPACE", "name": "qa-num", "multiValue": False, "values": ["43"], "origin": "OWN"},
    {"definitionId": 3, "level": "SPACE", "name": "qa-day", "multiValue": False, "values": ["1850-01-01"],
     "origin": "OWN"},
    {"definitionId": 5, "level": "SPACE", "name": "qa-owner", "multiValue": True, "values": ["ops"], "origin": "OWN"},
]}


def typed_client():
    client = FakeClient()
    client.on_query("TagValues", HELD)
    client.on_query("TagDefinitionsForType", TYPED)
    client.on_write("PUT", "/tags/values", {"values": []})
    return client


@pytest.mark.parametrize("desired, message", [
    ({"qa-num": ["Sanshodhan"]}, 'tag "qa-num": the value must be a whole number, not "Sanshodhan"'),
    ({"qa-num": ["101"]}, "must be between 1 and 100, not 101"),
    ({"qa-num": ["0"]}, "must be between 1 and 100, not 0"),
    ({"qa-env": ["  "]}, "cannot be empty"),
    ({"qa-env": ["too-long-value"]}, "at most 8 characters; this one has 14"),
    ({"qa-env": ["a", "b"]}, 'tag "qa-env" takes one value, not 2'),
    ({"qa-day": ["2026-02-30"]}, "must be a real date; 2026-02-30 does not exist"),
    ({"qa-day": ["30-12-2026"]}, 'must be a date as YYYY-MM-DD, not "30-12-2026"'),
    ({"qa-day": ["1899-12-31"]}, "must be a date from 1900-01-01 to 2099-12-31"),
    ({"qa-app": ["db"]}, 'must be one of web, not "db"'),
    ({"qa-owner": ["x" * 1025]}, "at most 1024 characters; this one has 1025"),
    ({"qa-owner": ["\u00e9" * 600]}, "at most 1024 bytes; this one is 1200 bytes"),
    ({"qa-owner": ["a\x00b"]}, "without NUL characters"),
    ({"qa-owner": [str(n) for n in range(1001)]}, "takes at most 1000 values on one object"),
    ({"qa-owner": []}, 'tag "qa-owner" is required, so its value cannot be cleared'),
])
def test_check_tags_refuses_values_the_server_would_refuse(desired, message):
    client = typed_client()
    with pytest.raises(InvalidTagValueError, match=re.escape(message)):
        check_tags(client, "DNS_RECORD", desired, object_id=5)
    assert client.writes_made() == []


def test_check_tags_accepts_valid_values_and_a_held_out_of_window_date():
    client = typed_client()
    check_tags(client, "DNS_RECORD", {"qa-env": ["testing"], "qa-num": ["+7"], "qa-day": ["1850-01-01"],
                                      "qa-app": ["web"], "qa-owner": ["ops"]}, object_id=5)
    check_tags(client, "DNS_RECORD", {"qa-day": ["2026-01-01\n"]}, object_id=5)


def test_purging_a_required_tag_is_refused_except_where_it_can_be_inherited():
    client = typed_client()
    with pytest.raises(InvalidTagValueError, match="qa-owner"):
        check_tags(client, "DNS_RECORD", {"qa-env": ["prod"]}, object_id=5, purge=True)
    check_tags(client, "SUBNET", {"qa-env": ["prod"], "qa-num": ["43"], "qa-day": ["1850-01-01"]}, object_id=5,
               purge=True)


def test_apply_tags_with_one_invalid_value_changes_nothing():
    client = typed_client()
    with pytest.raises(InvalidTagValueError, match="nothing was changed"):
        apply_tags(client, "DNS_RECORD", 5, {"qa-env": ["testing"], "qa-num": ["Sanshodhan"]}, purge=False)
    assert client.writes_made() == []


def test_apply_tags_names_tags_already_applied_when_a_later_write_fails():
    client = typed_client()

    def refuse(body):
        if body["definition_id"] == 2:
            raise OmniDDIError("PUT /tags/values returned HTTP 422")
        return {"values": body["values"]}
    client.on_write("PUT", "/tags/values", refuse)
    with pytest.raises(OmniDDIError, match='set tag "qa-num": .*; already applied: qa-env'):
        apply_tags(client, "DNS_RECORD", 5, {"qa-env": ["testing"], "qa-num": ["44"]}, purge=False)
    assert len(client.accepted_writes) == 1


def test_http_endpoint_ignores_environment_proxies(monkeypatch):
    monkeypatch.setenv("http_proxy", "http://proxy.test:3128")
    transport = Transport(Config(endpoint="http://127.0.0.1:8000", username="u", password="p"))
    proxies = [handler.proxies for handler in transport._opener.handlers if isinstance(handler, ProxyHandler)]
    assert proxies == []


def test_zero_timeout_is_rejected_not_replaced():
    with pytest.raises(ConfigError, match="greater than zero"):
        config_from_params({"endpoint": "https://omniddi.test", "username": "u", "password": "p",
                            "timeout": 0}).validate()
