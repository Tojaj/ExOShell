---
status: accepted
date: 2026-12-22
topics:
  - policy
  - providers
  - google-workspace
---

# 79. Grant Google API access through the provider and add a permissive policy

## Context

[ADR-0006](adr0006-policy-overlays-for-external-write-access.md) says that the
baseline policy is read-only for external services. For Google it was not. The
baseline listed about 28 Google API hosts
([ADR-0003](adr0003-googleapis-subdomains-enumerated-in-audit-policy.md)) with
full access in audit mode, which records writes but permits them. The rule also
applied without the Google provider, and to every general tool, not only `gws`.

Some users rely on those writes in daily work and trust what their agents read.

Options for Google:

1. Make the baseline rows read-only. The hosts stay reachable without the provider.
2. Move the hosts to the provider profile, read-only, and grant writes with overlays.
   GitHub and GitLab already work this way.

Options for daily work with writes:

1. Apply overlays after each launch. This is safe but repetitive.
2. Ship a second complete policy. OpenShell takes one policy file and has no
   include mechanism, so the file repeats the baseline.

## Decision

We will take option 2 in both cases.

- The `exoshell-gws-cli` profile will grant read-only access to the Google API hosts,
  for the `gws` binary only. It will also allow the reads that Google serves over
  `POST`, such as calendar free/busy.
- The baseline will drop those hosts. `google.com` will be read-only and enforced.
  `storage.googleapis.com` will allow only reads of Claude Code releases, which the
  version-bump skill needs.
- Four overlays will grant Google writes: `google-calendar`, `google-docs-drive`,
  `google-gmail-drafts` and `google-gmail-send`. Sending is separate because it
  cannot be undone. Sharing files and permanent deletion are in none of them.
- `policies/permissive.yaml` will be the baseline plus full Google API access for `gws`
  and the contents of the `github-issues-prs` and `gitlab-com-issues-mrs` overlays.
  `git push` will still need an overlay. No default or example will select this
  policy.
- A test will compare the permissive policy with the baseline and the two overlays.

## Consequences

- Without the Google provider, a sandbox cannot reach the Google APIs.
- Users must run `exoshell providers sync`. With the old profile and the new policy,
  `gws` is blocked. With the new profile and a custom policy that still has the
  Google rows in audit mode, OpenShell refuses to create the sandbox.
- Other tools, such as `curl` and Python, can no longer call the Google APIs.
- Services without an overlay, such as Chat, Tasks and Contacts, need a custom overlay
  or the permissive policy for writes.
- The permissive policy lets an agent that is misled by a mail or web page send, share
  or delete with the user's accounts. `--revert` keeps those writes, because it
  returns to the policy the sandbox was created with.
- `gitlab.com` is enforced in the permissive policy, so the GitLab provider can be
  attached without editing the file. The baseline still needs that edit.
- A new Google host in `gws` must be added to the profile and the permissive policy.

## References

- [Baseline policy](../policies/policy.yaml) and [permissive policy](../policies/permissive.yaml)
- [Google Workspace profile](../provider-profiles/provider-gws-cli.yaml)
- [Overlay guide](../docs/customize/overlays.md)
