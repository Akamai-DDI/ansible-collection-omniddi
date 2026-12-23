# OmniDDI Ansible Collection

`akamai_ddi.omniddi` automates OmniDDI DNS, DHCP and IPAM from Ansible playbooks and CI/CD pipelines.

## Contents

| Area | Plugins |
|------|---------|
| DNS | `dns_zone`, `dns_record`, `dns_zone_info`, `dns_record_info`, `dns_view_info` |
| IPAM | `ipam_container`, `ipam_subnet`, `ipam_address`, `ipam_container_info`, `ipam_subnet_info`, `ipam_node_info`, `ipam_next_free_ip_info`, `ipam_next_free_subnet_info` |
| DHCP | `dhcp_subnet`, `dhcp_host_reservation`, `dhcp_host_reservation_info`, `server_group_info` |
| Platform | `network_space_info`, `audit_log_info` |
| Lookups | `next_free_ip`, `next_free_subnet` |
| Inventory | `akamai_ddi.omniddi.omniddi` (DNS records and DHCP reservations, filtered by tags, views, zones and subnets) |

Every module supports check mode and diff mode, and reports `changed: false` when the object already matches.
Resource modules take `tags` / `tags_list` with `purge_tags`, and `approval_mode` (`fail` or `wait`) for changes that need approval.

## Connecting

Modules and plugins read their connection from options or environment variables:

| Variable | Purpose |
|----------|---------|
| `OMNIDDI_ENDPOINT` | Base URL, for example `https://omniddi.example.com` |
| `OMNIDDI_USERNAME` / `OMNIDDI_PASSWORD` | Automation account without MFA |
| `OMNIDDI_NETWORK_SPACE_ID` | Network space to work in; defaults to the account's landing space |
| `OMNIDDI_CA_CERT_PEM` | CA bundle for a private PKI |
| `OMNIDDI_INSECURE` | `true` turns off TLS verification (lab use only; a warning is printed) |
| `OMNIDDI_APPROVAL_MODE` | Default `approval_mode` |
| `OMNIDDI_SESSION_CACHE` | `false` turns off the session cache |

Set the connection once per play with the action group:

```yaml
- hosts: localhost
  module_defaults:
    group/akamai_ddi.omniddi.omniddi:
      endpoint: "{{ omniddi_endpoint }}"
      username: "{{ omniddi_username }}"
      password: "{{ omniddi_password }}"
  tasks:
    - akamai_ddi.omniddi.dns_record:
        view: default
        zone: corp.example.com
        name: www
        type: A
        values: ["{{ lookup('akamai_ddi.omniddi.next_free_ip', '10.20.1.0/24') }}"]
```

`module_defaults` only reaches modules. Lookups and the inventory plugin read the `OMNIDDI_*` variables, or take the
same options as keywords, for example `lookup('akamai_ddi.omniddi.next_free_ip', '10.20.1.0/24', endpoint=omniddi_endpoint)`.

Dynamic inventory (`hosts.omniddi.yml`):

```yaml
plugin: akamai_ddi.omniddi.omniddi
sources: [dns_records, host_reservations]
zones: [corp.example.com]
tags:
  Environment: prod
keyed_groups:
  - key: omniddi_tags.Role
    prefix: role
```

Session cache: OmniDDI limits logins per client IP, so access and refresh tokens are cached in
`~/.ansible/omniddi/sessions/` (one `0600` file per endpoint, user and space). The password is not stored; a salted
PBKDF2 digest of it ties each file to the current settings, so a changed password starts a new session.
The cache lives on the host that runs the module, so run OmniDDI tasks on the controller (`hosts: localhost` or
`delegate_to: localhost`). Turn it off with `OMNIDDI_SESSION_CACHE=false` on shared hosts.

## Install

Requires ansible-core 2.20 or later (tested with 2.22) and no extra Python packages.

Install a released version; the [releases page](https://github.com/Akamai-DDI/ansible-collection-omniddi/releases) lists them. Do not install from a branch: it is not a fixed, supported version.

From the release archive, before the version is on Ansible Galaxy:

```bash
ansible-galaxy collection install https://github.com/Akamai-DDI/ansible-collection-omniddi/releases/download/v3.3.0/akamai_ddi-omniddi-3.3.0.tar.gz
```

From the signed release tag in Git (needs `git` on the controller):

```bash
ansible-galaxy collection install git+https://github.com/Akamai-DDI/ansible-collection-omniddi.git,v3.3.0
```

From Ansible Galaxy, once the version is published there:

```bash
ansible-galaxy collection install akamai_ddi.omniddi:==3.3.0
```

To pin the version in a `requirements.yml`:

```yaml
collections:
  - name: https://github.com/Akamai-DDI/ansible-collection-omniddi/releases/download/v3.3.0/akamai_ddi-omniddi-3.3.0.tar.gz
    type: url
```

## Development

Requirements: Python 3.13+, GNU Make, `shellcheck`, Docker (for the secret scan).

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt -r requirements-test.txt
make sanity               # ansible-test sanity in a temporary ansible_collections/ tree
make build                # dist/akamai_ddi-omniddi-<version>.tar.gz
make units                # ansible-test units
make shellcheck test-release-scripts
```

## Versioning

`VERSION` is the single release version. `galaxy.yml` and `COLLECTION_VERSION` in `plugins/module_utils/transport.py` must hold the same value, and `CHANGELOG.md` must have a `## <version>` section; `make version-check` enforces all three, in CI and before every release.

Work toward the next version under `## <version> (Unreleased)` in `CHANGELOG.md`.

## Releasing

A pre-release is published automatically, then promoted by hand once it is tested.

1. **Prepare.** On `development`, set `VERSION`, the `version:` in `galaxy.yml` and `COLLECTION_VERSION` in `plugins/module_utils/transport.py` to the new version, and run `make changelog-date` to change `## <version> (Unreleased)` to today's date. Merge the change to `master`.
2. **Pre-release (automatic).** A push to `master` that changes `VERSION` or `CHANGELOG.md` runs **Publish pre-release**. It:
   - checks `VERSION`, `galaxy.yml` and `CHANGELOG.md` agree, that the version is not already released, and that the commit is on `master` (`.github/scripts/release-plan.sh`);
   - runs `ansible-test sanity` and the unit tests, then builds the collection;
   - creates a signed `v<version>` tag, then a GitHub **pre-release** with `akamai_ddi-omniddi-<version>.tar.gz`, `akamai_ddi-omniddi_<version>_SHA256SUMS` and its GPG signature `…_SHA256SUMS.sig`, plus build provenance attestations.

   An `(Unreleased)` heading skips the release. The workflow can also be started by hand from `master`; pushing a tag does not start it.
3. **Test** the pre-release by installing its archive URL (see *Install*).
4. **Promote (manual).** Run **Promote to full release** with the tag, for example `v3.3.0`. It refuses suffixed versions such as `v1.0.0-rc.1`, drafts, releases missing an asset and tags not on `master`, then marks the release as the latest full release (`.github/scripts/promote-release.sh`).

   Tick **publish_to_galaxy** to also upload the archive to Ansible Galaxy after its checksum is verified (`.github/scripts/publish-galaxy.sh`). A version uploaded to Galaxy cannot be replaced, so publish only a release you have tested.

Signatures are checked against the public key in `.github/keys/release-signing-key.asc`: an existing `v*` tag must be a signed tag from that key before it is released, and the `SHA256SUMS.sig` must verify before anything is uploaded to Galaxy. Keep that file in step with the `GPG_PRIVATE_KEY` secret.

Both release workflows run only from `master`, in the `PROD` environment. Restrict that environment's deployment branches to `master` only, require a reviewer, and keep the secrets below in the environment, not at repository level, so no other branch or workflow can read them:

| Secret | Used for |
|---|---|
| `GPG_PRIVATE_KEY`, `PASSPHRASE` | Signing the tag and the checksums |
| `GALAXY_API_KEY` | Publishing to Ansible Galaxy (only when `publish_to_galaxy` is ticked) |

## License

Mozilla Public License 2.0 (MPL-2.0); see [LICENSE](LICENSE).
