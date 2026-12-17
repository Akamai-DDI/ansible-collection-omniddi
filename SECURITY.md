# Security Policy

## Supported versions

Security fixes are released for the latest minor version of the collection.

| Version | Supported |
| ------- | --------- |
| 0.1.x   | Yes       |

## Reporting a vulnerability

Do not open a public issue, pull request or discussion for a security problem.

Report it privately through GitHub: open the repository's **Security** tab and choose **Report a vulnerability**. Include:

- the affected collection version and ansible-core version
- the module, lookup or inventory plugin involved
- steps or a playbook to reproduce, with any credentials, hostnames and addresses removed
- the impact you observed

We will acknowledge the report, keep you updated while we investigate, and credit you in the release notes if you wish.

## Verifying releases

Each GitHub release carries the collection archive, a `SHA256SUMS` file and its detached signature `SHA256SUMS.sig`, made with the release key in [.github/keys/release-signing-key.asc](.github/keys/release-signing-key.asc).

```bash
gpg --import .github/keys/release-signing-key.asc
gpg --verify akamai_ddi-omniddi_<version>_SHA256SUMS.sig akamai_ddi-omniddi_<version>_SHA256SUMS
sha256sum --check --ignore-missing akamai_ddi-omniddi_<version>_SHA256SUMS
```

Releases also carry GitHub build provenance attestations, which you can check with:

```bash
gh attestation verify akamai_ddi-omniddi-<version>.tar.gz --repo Akamai-DDI/ansible-collection-omniddi
```
