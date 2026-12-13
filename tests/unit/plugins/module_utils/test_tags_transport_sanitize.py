# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI. All rights reserved.

from __future__ import annotations

import pytest

from urllib.request import ProxyHandler

from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.common import config_from_params
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.errors import ConfigError, UnknownTagsError
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.sanitize import sanitize_logs, sanitize_text
from ansible_collections.akamai_ddi.omniddi.plugins.module_utils.tags import (
    apply_tags,
    check_tag_names,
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
    {"id": 2, "level": "SPACE", "name": "Owner", "dataType": "LIST", "multiValue": True},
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


def test_check_tag_names_skips_definitions_when_every_tag_is_held():
    client = FakeClient()
    client.on_query("TagValues", ROWS)
    check_tag_names(client, "DNS_ZONE", {"Environment": ["prod"], "Owner": []}, object_id=5)
    assert [call[1] for call in client.calls] == ["TagValues"]


def test_check_tag_names_refuses_unknown_names_for_new_objects():
    client = FakeClient()
    client.on_query("TagDefinitionsForType", DEFINITIONS)
    with pytest.raises(UnknownTagsError, match="Typo"):
        check_tag_names(client, "DNS_ZONE", {"Typo": ["x"]})


def test_http_endpoint_ignores_environment_proxies(monkeypatch):
    monkeypatch.setenv("http_proxy", "http://proxy.test:3128")
    transport = Transport(Config(endpoint="http://127.0.0.1:8000", username="u", password="p"))
    proxies = [handler.proxies for handler in transport._opener.handlers if isinstance(handler, ProxyHandler)]
    assert proxies == []


def test_zero_timeout_is_rejected_not_replaced():
    with pytest.raises(ConfigError, match="greater than zero"):
        config_from_params({"endpoint": "https://omniddi.test", "username": "u", "password": "p",
                            "timeout": 0}).validate()
