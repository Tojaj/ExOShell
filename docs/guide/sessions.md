# Sessions and credentials

OpenShell generates a unique sandbox name for each launcher invocation. Each
sandbox has `managed-by=exoshell`, `project=<normalized project basename>`,
and `agent=<selected agent>` labels. The runner passes `--no-keep`, so the
sandbox is deleted when the agent exits. For debugging, pass `--keep` to retain
the sandbox instead. With `--no-share`, the project label is `project=ephemeral`.

Discover launcher-created sandboxes with labels:

```bash
openshell sandbox list --selector managed-by=exoshell
openshell sandbox list --selector managed-by=exoshell,project=exoshell -o json
```

The default `sandbox list` table does not show labels; use a selector or JSON
or YAML output to inspect them.

## Credentials and state

API credentials remain provider-backed placeholders. Claude Code supports an
Anthropic API key here, or a subscription setup token
(`CLAUDE_CODE_OAUTH_TOKEN`) through the subscription provider profile.
Interactive subscription login remains out of scope because it needs
sandbox-readable persistent credentials. OpenCode can use the provided OpenAI,
Anthropic, or OpenRouter profiles.

!!! warning "Do not use OpenCode `/connect`"
    It writes readable credentials to
    `~/.local/share/opencode/auth.json`. The attached provider already supplies
    the key as a placeholder.

Agent state remains in the sandbox container layer. It is discarded with the
default `--no-keep` lifecycle, including histories, onboarding choices,
user-level model selections, and credentials written by interactive login
flows. A sandbox launched with `--keep` retains that state for debugging and
must be deleted after investigation. Project-owned `.claude/`, `.opencode/`,
and `opencode.json` files survive under `/workspace`.

When Claude Code starts through the launcher, `exoshell-agent` records
onboarding as complete, sets the theme to match the terminal if none is
saved, and trusts only the selected `/workspace` project. These entries are
rewritten on each start, so fresh sandboxes skip the first-run pages. A bare
`claude` typed inside the sandbox does not get this treatment.
