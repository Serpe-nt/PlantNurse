# Security policy

## Supported versions

Only the latest release gets security fixes. Container images are published to `ghcr.io/serpe-nt/plantnurse`: `latest` and the `X.Y.Z`, `X.Y` and `X` tags follow releases, and `edge` follows `main`.

## Reporting a vulnerability

Please report a vulnerability privately through [GitHub private vulnerability reporting](https://github.com/Serpe-nt/PlantNurse/security/advisories/new), not in a public issue. Include the affected version or image digest, how to reproduce it, and the impact you expect.

## Verifying an image

Every published image is built by this repository's release workflow from a commit that passed CI, scanned before any tag points at it, signed with Sigstore (keyless), and published with SLSA build provenance and an SPDX SBOM. Pin the digest from the release notes, then check it:

```sh
cosign verify ghcr.io/serpe-nt/plantnurse@sha256:<digest> \
  --certificate-identity-regexp '^https://github\.com/Serpe-nt/PlantNurse/\.github/workflows/release\.yml@refs/(heads/main|tags/v[0-9]+\.[0-9]+\.[0-9]+.*)$' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com

gh attestation verify oci://ghcr.io/serpe-nt/plantnurse@sha256:<digest> --repo Serpe-nt/PlantNurse
```
