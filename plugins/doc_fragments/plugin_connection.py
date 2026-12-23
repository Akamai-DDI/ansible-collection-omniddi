# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations


class ModuleDocFragment:
    DOCUMENTATION = r"""
options:
  endpoint:
    description: Base URL of the OmniDDI server. Must use https unless it points at localhost.
    type: str
    env:
      - name: OMNIDDI_ENDPOINT
  username:
    description: Email or LDAP user name of an automation account without MFA.
    type: str
    env:
      - name: OMNIDDI_USERNAME
  password:
    description: Password of O(username).
    type: str
    env:
      - name: OMNIDDI_PASSWORD
  network_space_id:
    description: Network space to work in. Defaults to the account's landing network space.
    type: int
    env:
      - name: OMNIDDI_NETWORK_SPACE_ID
  validate_certs:
    description:
      - Verify the server's TLS certificate. Set to V(false) only for test systems.
      - When not set, verification is on unless E(OMNIDDI_INSECURE) is true.
    type: bool
  ca_cert_pem:
    description: PEM-encoded CA certificate(s) trusted in addition to the system store.
    type: str
    env:
      - name: OMNIDDI_CA_CERT_PEM
  client_cert_pem:
    description: PEM-encoded client certificate for mutual TLS.
    type: str
    env:
      - name: OMNIDDI_CLIENT_CERT_PEM
  client_key_pem:
    description: PEM-encoded private key for O(client_cert_pem).
    type: str
    env:
      - name: OMNIDDI_CLIENT_KEY_PEM
  proxy_url:
    description: HTTP(S) proxy URL.
    type: str
    env:
      - name: OMNIDDI_PROXY_URL
  max_retries:
    description: Retries for reads after network errors, HTTP 429 and HTTP 5xx, between 0 and 10.
    type: int
    default: 3
    env:
      - name: OMNIDDI_MAX_RETRIES
  timeout:
    description: Time budget in seconds for the whole lookup.
    type: int
    default: 600
    env:
      - name: OMNIDDI_TIMEOUT
  session_cache:
    description: Reuse one sign-in across tasks by keeping session tokens in a file readable only by the current user.
    type: bool
    default: true
    env:
      - name: OMNIDDI_SESSION_CACHE
"""
