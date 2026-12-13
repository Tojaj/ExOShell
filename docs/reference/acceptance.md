# Acceptance checks

This checklist is for maintainers and contributors validating a change to
ExOShell itself; daily use needs none of it. ExOShell targets OpenShell
**0.1.12** exclusively (v0.1.5 support dropped; see
[0.1.12 upgrade guide](upgrade-openshell-0.1.12.md)).

For each agent, launch a sandbox and verify the working directory, `sandbox`
user, host-owned writes below `/workspace`, and the agent-specific state paths.
Then verify inference through each configured backend and GitHub/GitLab CLI
access. Recreate the sandbox and confirm runtime history is absent.

## Smoke tests

After recreating the sandbox, verify identity and configuration without printing
credential variables:

```bash
id -un
printf '%s\n' "$HOME" "$PWD"
command -v gh glab git
printf '%s\n' "$GH_HOST" "$GITLAB_HOST"
gh auth status --hostname github.example.com
glab auth status --hostname gitlab.example.com
git ls-remote https://github.example.com/example/project.git
git ls-remote https://gitlab.example.com/example/project.git
```

Expected results:

- The user is `sandbox`, home is `/sandbox`, and the project is below
  `/workspace`.
- API queries, clone, and fetch work at baseline.
- API mutations and Git pushes remain blocked until explicitly allowed by both
  policy and token scope.
- `openshell policy get <sandbox> --full` contains one GraphQL endpoint for
  each configured source-control host.

When a request fails, inspect `openshell logs <sandbox> --tail --source sandbox`.
Check the destination, binary path, HTTP method and path, policy enforcement,
and `credential_endpoint_mismatch`. Fix a credential endpoint mismatch in the
provider profile only when the destination is an intended credential recipient;
widening user policy alone does not change credential binding. On 0.1.12,
`firewall_rule.name` is the allowing/denying policy (`-` when none/multiple);
use `unmapped.matched_policies` plus `firewall_rule.version`/`active_generation`
for policy correlation and supervisor Process Activity for entrypoint/exec/SSH
start/exit. Sandbox attribution moved in v0.1.8: prefer `resources[] type=sandbox`
and `unmapped.sandbox_id/sandbox_name` over top-level `container.uid/name`.
OCSF is native 1.8.0 only.

Before gateway acceptance, run offline checks in the checkout:

```bash
python3 -m unittest discover -s tests -v
openshell policy lint policies/policy.yaml
openshell provider profile lint -f provider-profiles/provider-codex-cli.yaml
```

## Upstream references (v0.1.12 versioned)

- [OpenShell provider profiles](https://docs.nvidia.com/openshell/v0.1.12/how-it-works/providers/profiles.md)
- [OpenShell policy schema](https://docs.nvidia.com/openshell/v0.1.12/how-it-works/policies/schema.md)
- [OpenShell compute drivers and custom
  images](https://docs.nvidia.com/openshell/v0.1.12/how-it-works/sandboxes/runtimes.md)
- [OpenShell gateway configuration](https://docs.nvidia.com/openshell/v0.1.12/how-it-works/gateways/configuration.md)
- [`sandboxes/exoshell-base/README.md`](https://github.com/Tojaj/ExOShell/blob/main/sandboxes/exoshell-base/README.md)
- [`sandboxes/local-user/README.md`](https://github.com/Tojaj/ExOShell/blob/main/sandboxes/local-user/README.md)
- [`ARCHITECTURE.md`](https://github.com/Tojaj/ExOShell/blob/main/ARCHITECTURE.md)
