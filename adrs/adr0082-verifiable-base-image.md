---
status: accepted
date: 2026-12-22
topics:
  - sandbox-image
  - security
  - ci
---

# 82. Let users verify the published base image

## Context

Users pull the base image by a tag that anyone able to push to the registry can move.
Nothing tied the image to this repository, so a pushed replacement looked like a normal
update. [ADR-0074](adr0074-pin-download-checksums.md) pinned the checksums of direct
downloads but left Claude Code to an install script piped into `bash`. No job looked for
known vulnerabilities in the finished image.

Options for tying the image to its source:

1. **BuildKit provenance** (`--provenance`). Stored in the image index, which changes the
   digest on every build and works against [ADR-0072](adr0072-reproducible-image-layers.md).
   It is not signed.
2. **Cosign.** Works with any registry, but needs a tool users do not have yet.
3. **GitHub artifact attestations.** Signed with a short-lived certificate that names the
   workflow and Git ref, stored beside the image, checked with the GitHub CLI.

Options for the scanner: Trivy or Grype. Trivy's releases and actions were
[compromised in March 2026](https://github.com/aquasecurity/trivy/security/advisories/GHSA-69fq-xp46-6x23).

## Decision

- The publishing workflows will attest the image digest with `actions/attest` before they
  push a tag.
- `exoshell image pull` will run `gh attestation verify` on the digest it pulled. It
  requires the workflow that publishes this version (`image.yaml` on `main`, or
  `release.yaml` on the version's tag) and a GitHub-hosted runner. A failed check is an
  error, and `--no-verify` skips it. A missing `gh` is a warning, because ExOShell does
  not need `gh` otherwise. The command fetches the signed attestation from GitHub's
  public API itself and passes it to `gh`, which then needs no login.
- The Dockerfile will download the Claude Code binary directly and check a pinned
  SHA-256, like the other tools. `check_versions.py --set` reads it from Anthropic's
  release manifest.
- The image workflow will scan each build with Grype, installed from a release archive
  with a pinned checksum. The run summary counts all vulnerabilities that have a fix. For
  `main`, those rated High or Critical also go to code scanning; the first scan listed 563
  alerts there, too many to act on. `kubectl` is skipped because it is a hard link to
  `oc`. The scan does not block publishing: a finding must not hold back a rebuild that
  fixes other packages.
- Each image build will upgrade the packages of the Ubuntu base image, so that security
  fixes arrive with the daily build instead of the next `BASE_IMAGE` bump.

## Consequences

- Moving the tag, or pushing from another branch or workflow, no longer goes unnoticed by
  users who run `exoshell image pull` with `gh` installed.
- The API allows 60 requests an hour per address without a login. It returns the
  attestation inline, which GitHub's documentation does not show. If that changes, the
  check fails with "unknown format" and needs an update.
- The check does not cover an image that the gateway pulls by itself on first launch, or
  one selected with `--image`.
- The check runs after the pull, so a rejected image stays in local storage.
- Images published before this decision have no attestation and fail the check.
- Someone who can change `main` can still publish an attested image. Attestation proves
  where an image was built, not that its content is good.
- Indirect npm and Python dependencies in the image are still resolved at build time.
- The image no longer includes `skopeo`. Ubuntu packages it in `universe`, last rebuilt it
  in July 2025, and it brought in unused container network plugins. Together they caused
  many of the alerts. `oras` covers registry reads, but not other image formats. The
  registry providers still allow `skopeo`, for users who add it to a derived image.
- An Ubuntu fix changes the apt and `gh` layers, about 40 MB of the 675 MB image, for
  users who then pull it. Upgraded files are stored in addition to those of the base, so
  bumping `BASE_IMAGE` now and then still keeps the image small.
- Some findings stay until upstream acts. For example, npm must update the packages it
  bundles.
- Nothing updates the Grype pin on its own. The `bump-exoshell-base-versions` skill
  reports new releases and updates the version and checksum together.

## References

- [`image_pull.py`](../src/exoshell/commands/image_pull.py)
- [Image workflow](../.github/workflows/image.yaml)
- [GitHub: artifact attestations](https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations/use-artifact-attestations)
- [`gh attestation verify`](https://cli.github.com/manual/gh_attestation_verify)
