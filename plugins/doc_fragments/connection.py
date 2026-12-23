# -*- coding: utf-8 -*-
# Copyright (c) 2026 Akamai-DDI
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations


class ModuleDocFragment:
    DOCUMENTATION = r"""
options:
  endpoint:
    description:
      - Base URL of the OmniDDI server, for example C(https://omniddi.example.com).
      - Must use https unless it points at localhost.
      - If not set, the E(OMNIDDI_ENDPOINT) environment variable is used.
    type: str
  username:
    description:
      - Email or LDAP user name of an automation account without MFA.
      - If not set, the E(OMNIDDI_USERNAME) environment variable is used.
    type: str
  password:
    description:
      - Password of O(username).
      - If not set, the E(OMNIDDI_PASSWORD) environment variable is used.
    type: str
  network_space_id:
    description:
      - Network space to work in. Defaults to the account's landing network space.
      - If not set, the E(OMNIDDI_NETWORK_SPACE_ID) environment variable is used.
    type: int
  validate_certs:
    description:
      - Verify the server's TLS certificate. Set to V(false) only for test systems.
      - If not set, verification is on unless the E(OMNIDDI_INSECURE) environment variable is true.
    type: bool
  ca_cert_pem:
    description:
      - PEM-encoded CA certificate(s) trusted in addition to the system store.
      - If not set, the E(OMNIDDI_CA_CERT_PEM) environment variable is used.
    type: str
  client_cert_pem:
    description:
      - PEM-encoded client certificate for mutual TLS. Requires O(client_key_pem).
      - If not set, the E(OMNIDDI_CLIENT_CERT_PEM) environment variable is used.
    type: str
  client_key_pem:
    description:
      - PEM-encoded private key for O(client_cert_pem).
      - If not set, the E(OMNIDDI_CLIENT_KEY_PEM) environment variable is used.
    type: str
  proxy_url:
    description:
      - HTTP(S) proxy URL. Without it the standard proxy environment variables apply.
      - If not set, the E(OMNIDDI_PROXY_URL) environment variable is used.
    type: str
  max_retries:
    description:
      - Retries for reads after network errors, HTTP 429 and HTTP 5xx. Writes are never retried. Between 0 and 10.
      - If not set, the E(OMNIDDI_MAX_RETRIES) environment variable is used, else V(3).
    type: int
  timeout:
    description:
      - Time budget in seconds for the whole operation, including waits for agent tasks and approvals.
      - If not set, the E(OMNIDDI_TIMEOUT) environment variable is used, else V(600).
    type: int
  session_cache:
    description:
      - Reuse one sign-in across tasks by keeping the session tokens in a file readable only by the current user,
        under C(~/.ansible/omniddi/sessions). OmniDDI limits sign-ins per IP address, so turning this off can slow
        large playbooks down.
      - The file is written on the host that runs the module; run OmniDDI tasks on the controller to keep it there.
      - If not set, the E(OMNIDDI_SESSION_CACHE) environment variable is used, else V(true).
    type: bool
notes:
  - The modules call the OmniDDI API from the machine they run on, usually C(localhost).
  - Use the C(akamai_ddi.omniddi.omniddi) action group with C(module_defaults) to set connection options once.
"""

    APPROVAL = r"""
options:
  approval_mode:
    description:
      - What to do when OmniDDI routes the change through change management.
      - V(fail) stops with the approval request id; run the playbook again once the request is applied.
      - V(wait) waits until the request is applied, within O(timeout).
      - If not set, the E(OMNIDDI_APPROVAL_MODE) environment variable is used, else V(fail).
    type: str
    choices: [fail, wait]
"""

    TAGS = r"""
options:
  tags:
    description:
      - Single-value tags, as a mapping of tag name to value. The tag definitions must already exist in OmniDDI.
      - Tags are left unchanged when neither O(tags) nor O(tags_list) is set.
    type: dict
  tags_list:
    description:
      - Multi-value tags, as a mapping of tag name to a list of values.
      - A name cannot be in both O(tags) and O(tags_list).
    type: dict
  purge_tags:
    description:
      - Remove the object's own tags that are not in O(tags) or O(tags_list). Inherited tags are never changed.
    type: bool
    default: true
"""
