# Grant writes with policy overlays

A **policy overlay** is a small YAML fragment of `network_policies` that is
composed with a *running* sandbox's policy and pushed to it with
`openshell policy set`. Overlays make one extra capability active for one
sandbox, without editing the baseline policy and without recreating the
sandbox.

Use an overlay when the baseline's read-only grants are not enough for the task
at hand, for example to let an agent open a pull request or push a branch. The
baseline policy and the source-control provider profiles deliberately permit
API reads, clone, and fetch only; see [GitHub and GitLab](../integrations/forges.md).

Overlays change only `network_policies`. Filesystem, Landlock, and process
settings always come from the live sandbox, because they become static once the
sandbox starts. Changing those still requires a new sandbox with an edited
[policy](policies.md).

## Available overlays

Each file under `policy-overlays/` grants one capability, so capabilities can be
granted and revoked independently:

| Overlay | Grants | Does not grant |
| --- | --- | --- |
| `github-issues-prs.yaml` | GraphQL and `gh api` REST writes for issues, comments, pull requests, reviews, labels, assignees | Merges, auto-merge, REST `DELETE`, destructive mutations, `git push` |
| `github-push.yaml` | HTTPS `git push` to `github.com` | GitHub API writes |
| `github-graphql-audit.yaml` | Debugging only: switches the GitHub GraphQL entry to `audit` so blocked operations appear in the logs | Anything intended for routine use |
| `gitlab-com-issues-mrs.yaml` | `glab` REST writes for issues, notes, merge requests, and MR notes on `gitlab.com` | GraphQL mutations, deletes, approvals, merges, push |
| `gitlab-com-push.yaml` | HTTPS `git push` to `gitlab.com` | Issue or MR authorship |
| `google-calendar.yaml` | `gws` creating, editing, moving and deleting events, which can invite guests | Calendar sharing, changes to whole calendars |
| `google-docs-drive.yaml` | `gws` creating and editing Docs, Sheets, Slides and Drive files, comments, moving to trash | Sharing, permanent deletion, shared drive settings |
| `google-gmail-drafts.yaml` | `gws` creating and editing drafts | Sending, labels, settings |
| `google-gmail-send.yaml` | `gws` sending mail and drafts | Creating drafts, labels, settings |
| `ubuntu-updates.yaml` | APT reads from `archive.ubuntu.com` and `security.ubuntu.com` | Filesystem permissions needed to install packages |

`github-issues-prs.yaml` scopes its REST endpoint to `gh`, so use `gh api`
rather than `curl` for those writes.

The Google overlays need the [`exoshell-gws-cli`](../integrations/google-workspace.md)
provider, which grants the reads.

If you need these writes in most sessions and trust what the agent reads, the
[permissive policy](policies.md#permissive-policy) includes the GitHub, GitLab.com
and Google writes from the start.

## Apply and revert

Run these commands on the gateway host. Launch the sandbox with `--keep` so it
outlives the agent, look up the name OpenShell assigned to it, then apply
overlays:

```bash
exoshell agent --keep --policy policies/policy.yaml /path/to/project
openshell sandbox list --selector managed-by=exoshell
```

```bash
# Enable GitHub issue and PR writes.
exoshell policy apply --sandbox <sandbox-name> github-issues-prs

# Combine independent capabilities.
exoshell policy apply --sandbox <sandbox-name> github-issues-prs github-push

# Inspect the live-to-final change without applying it.
exoshell policy apply --sandbox <sandbox-name> --dry-run github-issues-prs

# Restore the policy the sandbox was created with and remove every active overlay.
exoshell policy apply --sandbox <sandbox-name> --revert

# Start from the baseline, then enable exactly the named capability.
exoshell policy apply --sandbox <sandbox-name> --revert github-issues-prs
```

Bare names are looked up in the [ExOShell data directories](../guide/configuration.md) and the `.yaml` suffix is
optional. Applying the same overlay twice is idempotent. Delete the retained
sandbox when the work is finished; overlays live only as long as it does.

!!! warning "An overlay widens what the agent can do"
    A granted capability stays active for the whole session, for every command
    the agent runs. Grant the narrowest overlay that unblocks the task, prefer
    `--dry-run` first, and revert when the task is done.

## Where `--revert` finds the baseline

`--revert` starts from the `network_policies` the sandbox was created with.
OpenShell keeps them as the first revision of the sandbox's policy
(`openshell policy list <sandbox-name>`), so revert works from any directory or
host and also for `--no-policy` launches. Later edits to the policy file have no
effect. Pass a file to start from that instead:

```bash
exoshell policy apply --sandbox <sandbox-name> --revert --base-file ./policies/policy.yaml
```

## Write your own

An overlay replaces every `network_policies` entry it names **as a whole**; it
does not merge recursively with the live or baseline entry. Repeat every field
the replacement entry needs. Entries with distinct names compose. For another
GitLab or GitHub Enterprise instance, add a separate provider profile, baseline
policy key, and host-specific overlays instead of substituting hostnames, so
each instance's grants stay auditable. The
command runs `openshell policy lint` on the composed result before applying it.

For the complete composition rules, local validation checks, and instructions
for contributing an overlay, see
[`policy-overlays/README.md`](https://github.com/Tojaj/ExOShell/blob/main/policy-overlays/README.md)
and [ADR-0078](https://github.com/Tojaj/ExOShell/blob/main/adrs/adr0078-policy-apply-command-and-revision-revert.md).
