# Inference providers

*Run these commands on the gateway host, from your ExOShell checkout: the paths
are relative to it. Blocks marked as sandbox commands run inside a sandbox.*

## Codex CLI

!!! tip "Quick setup"
    `exoshell providers add exoshell-codex-cli` lints, imports and creates the
    provider, and prompts for any credential. The commands below are the manual
    equivalent with the `openshell` CLI.

`exoshell-codex-cli` runs Codex with an OpenAI API key, rather than ChatGPT OAuth. It
allows unresolved provider placeholders in inference request bodies so a
credential from another provider is never substituted into a conversation sent
to OpenAI.

Do not attach it with `exoshell-opencode-openai`: both export `OPENAI_API_KEY`.

```bash
openshell provider profile lint -f provider-profiles/provider-codex-cli.yaml
openshell provider profile import -f provider-profiles/provider-codex-cli.yaml
```

```bash
openshell provider create --name exoshell-codex \
  --type exoshell-codex-cli --credential OPENAI_API_KEY
```

The custom profile supplies `OPENAI_API_KEY`; the built-in Codex profile uses
`CODEX_AUTH_*` authentication instead. OpenShell's native classifier forwards
valid conversation placeholders without resolving their secret values. Body
rewriting and `allow_uninspected_credentials` remain disabled. See
[ADR-0042](https://github.com/Tojaj/ExOShell/blob/main/adrs/adr0042-native-inference-body-classification.md).

At startup, the image helper runs `codex login --with-api-key` with the
provider placeholder when `OPENAI_API_KEY` is set, so Codex starts logged in
without a real key in the sandbox. The login is saved under `CODEX_HOME`
(normally `/sandbox/.codex`) and discarded with the sandbox. Bare `codex`
subcommands bypass this step but can reuse the saved login. See
[ADR-0033](https://github.com/Tojaj/ExOShell/blob/main/adrs/adr0033-provider-backed-codex-login.md).

Smoke test by launching Codex with the provider and asking it to complete a
small request:

```bash
exoshell agent --policy policies/policy.yaml --agent codex --provider exoshell-codex . -- exec 'reply with OK'
```

## Claude Code CLI

!!! tip "Quick setup"
    `exoshell providers add exoshell-claude-code-cli` lints, imports and creates
    the provider, and prompts for any credential. The commands below are the
    manual equivalent with the `openshell` CLI.

`exoshell-claude-code-cli` supplies an Anthropic API key to Claude Code. Inference
request bodies can contain opaque placeholders from other providers, so the
native body classifier forwards valid placeholders unchanged. Only the
authentication header resolves the API key; inference body rewriting stays disabled.

Do not attach it with `exoshell-opencode-anthropic`: both export `ANTHROPIC_API_KEY`.
Interactive subscription login is not supported because it requires
sandbox-readable persistent credentials. For a Claude subscription, use the
setup-token profile below instead.

```bash
openshell provider profile lint -f provider-profiles/provider-claude-code-cli.yaml
openshell provider profile import -f provider-profiles/provider-claude-code-cli.yaml
```

```bash
openshell provider create --name exoshell-claude-code \
  --type exoshell-claude-code-cli --credential ANTHROPIC_API_KEY
```

The provider keeps the API key behind an OpenShell placeholder rather than
placing readable credentials in Claude Code state.

Smoke test:

```bash
exoshell agent --policy policies/policy.yaml --agent claude --provider exoshell-claude-code . -- \
  -p 'reply with OK'
```

## Claude Code subscription (setup token)

!!! tip "Quick setup"
    `exoshell providers add exoshell-claude-code-subscription` lints, imports
    and creates the provider, and prompts for any credential. The commands below
    are the manual equivalent with the `openshell` CLI.

`exoshell-claude-code-subscription` runs Claude Code on a Claude Pro, Max,
Ultra, Team, or Enterprise subscription instead of a Console API key. The
credential is the long-lived token printed by `claude setup-token`, intended
for environments where interactive browser login is unavailable. Claude Code
sends it as a Bearer token and usage draws from the subscription plan limits.
Only the `Authorization` header resolves the token; the sandbox sees a
placeholder and needs no OAuth state files or refresh flow. See
[ADR-0053](https://github.com/Tojaj/ExOShell/blob/main/adrs/adr0053-claude-code-subscription-setup-token.md).

Generate the token on the gateway host, outside any sandbox, and complete the
browser approval yourself. The command prints the token once and saves it
nowhere, so copy it straight into the provider creation prompt. Keep it out of
shell history, configuration files, and command-line literals, and treat it
like an API key: rotate or revoke it with the
[secret rotation helper](manage-providers.md#rotate-provider-secrets) if it may have leaked.

Claude Code does not need to be installed on the gateway host. If it is not
installed there, run `setup-token` ephemerally from the already-built ExOShell
image instead:

```bash
podman run --rm -it --entrypoint /usr/local/bin/claude \
  ghcr.io/tojaj/exoshell-base:main setup-token
```

The entrypoint override is needed because the image otherwise starts
`/bin/bash`. Open the printed authorization URL in a browser, approve with
your subscription account, and paste the callback code back at the prompt.
The token is printed once and the container is discarded with `--rm`. The
token is portable, so generating it with a Claude Code installation on
another machine works too.

!!! warning "Never attach an API-key provider beside it"
    Claude Code gives `ANTHROPIC_API_KEY` precedence over
    `CLAUDE_CODE_OAUTH_TOKEN`. Do not attach `exoshell-claude-code-subscription`
    together with `exoshell-claude-code` or `exoshell-opencode-anthropic`;
    billing would silently follow the API key instead of the subscription.

```bash
openshell provider profile lint -f provider-profiles/provider-claude-code-subscription.yaml
openshell provider profile import -f provider-profiles/provider-claude-code-subscription.yaml
```

```bash
openshell provider create --name exoshell-claude-code-subscription \
  --type exoshell-claude-code-subscription --credential CLAUDE_CODE_OAUTH_TOKEN
```

Configure it for Claude Code only, replacing the API-key provider:

```toml
[agents.claude]
providers = ["exoshell-claude-code-subscription"]
```

A setup token authenticates model requests only: Remote Control and
`claude.ai` connectors are unavailable in the sandbox, while locally
configured MCP servers still work. Interactive subscription login (`/login`)
remains unsupported because it stores readable refresh credentials in the
sandbox.

Smoke test:

```bash
exoshell agent --policy policies/policy.yaml --agent claude --provider exoshell-claude-code-subscription . -- \
  -p 'reply with OK'
```

In an interactive session, `/status` should report the
`CLAUDE_CODE_OAUTH_TOKEN` subscription credential. If Claude instead prompts
for login, check that no other attached provider exports `ANTHROPIC_API_KEY`.

## OpenCode built-in inference

Models served through `opencode.ai`, including free models in OpenCode's model
picker, use the baseline policy's `opencode_site` endpoint rather than the
OpenAI, Anthropic, or OpenRouter profiles below. It uses OpenShell's native body
classifier, as do the inference provider profiles. Valid issued placeholders
and unknown literals pass as opaque text; invalid, revoked, or expired references
can be denied. Body credential rewriting stays disabled. See
[ADR-0042](https://github.com/Tojaj/ExOShell/blob/main/adrs/adr0042-native-inference-body-classification.md).

If OpenCode reports "A credential placeholder in the request body cannot be
forwarded", check that the CLI, gateway, and supervisor versions match and the
referenced provider is still valid. Recreate the session after provider changes
if it retains stale placeholders. Do not restore the broad scanning exception
or enable body credential rewriting to bypass the error.

To smoke-test, select an available model served by `opencode.ai`, send a prompt
containing a synthetic string such as `openshell:resolve:env:example_TOKEN`, and
send a follow-up. Both requests should reach inference without the body
credential denial. Never use a real credential for this test.

## OpenCode with OpenRouter

!!! tip "Quick setup"
    `exoshell providers add exoshell-opencode-openrouter` lints, imports and
    creates the provider, and prompts for any credential. The commands below are
    the manual equivalent with the `openshell` CLI.

`exoshell-opencode-openrouter` supplies an OpenRouter API key to OpenCode. It is the
default OpenCode provider in the example launcher configuration.

!!! warning "Do not use OpenCode's `/connect` flow"
    It writes readable credentials to `~/.local/share/opencode/auth.json`.
    OpenCode must consume the provider-exported placeholder instead. The same
    applies to the OpenAI and Anthropic OpenCode providers below.

```bash
openshell provider profile lint -f provider-profiles/provider-opencode-openrouter.yaml
openshell provider profile import -f provider-profiles/provider-opencode-openrouter.yaml
```

```bash
openshell provider create --name exoshell-opencode-openrouter \
  --type exoshell-opencode-openrouter --credential OPENROUTER_API_KEY
```

The profile grants OpenCode access only to OpenRouter and retains opaque
placeholders in inference request bodies.

Smoke test by starting OpenCode with a known OpenRouter model:

```bash
exoshell agent --policy policies/policy.yaml --agent opencode --provider exoshell-opencode-openrouter . -- \
  run --model openrouter/example 'reply with OK'
```

(The v2 TUI accepts no `--model` flag; use `run --model` for non-interactive
smoke tests. See [ADR-0040](https://github.com/Tojaj/ExOShell/blob/main/adrs/adr0040-opencode-v2-migration.md).)

## OpenCode with OpenAI

!!! tip "Quick setup"
    `exoshell providers add exoshell-opencode-openai` lints, imports and creates
    the provider, and prompts for any credential. The commands below are the
    manual equivalent with the `openshell` CLI.

`exoshell-opencode-openai` supplies an OpenAI API key to OpenCode. Use it when OpenCode
should call OpenAI directly instead of OpenRouter.

Do not attach it with `exoshell-codex`: both export `OPENAI_API_KEY`. Do not use
OpenCode's `/connect` flow because it persists readable credentials.

```bash
openshell provider profile lint -f provider-profiles/provider-opencode-openai.yaml
openshell provider profile import -f provider-profiles/provider-opencode-openai.yaml
```

```bash
openshell provider create --name exoshell-opencode-openai \
  --type exoshell-opencode-openai --credential OPENAI_API_KEY
```

The profile keeps the key provider-backed while allowing OpenCode's inference
requests to carry opaque placeholders from other integrations.

Smoke test by launching OpenCode with this provider and selecting an OpenAI
model supported by the image configuration.

## OpenCode with Anthropic

!!! tip "Quick setup"
    `exoshell providers add exoshell-opencode-anthropic` lints, imports and
    creates the provider, and prompts for any credential. The commands below are
    the manual equivalent with the `openshell` CLI.

`exoshell-opencode-anthropic` supplies an Anthropic API key to OpenCode. Use it when
OpenCode should call Anthropic directly.

Do not attach it with `exoshell-claude-code`: both export `ANTHROPIC_API_KEY`. Do not
use OpenCode's `/connect` flow because it persists readable credentials.

```bash
openshell provider profile lint -f provider-profiles/provider-opencode-anthropic.yaml
openshell provider profile import -f provider-profiles/provider-opencode-anthropic.yaml
```

```bash
openshell provider create --name exoshell-opencode-anthropic \
  --type exoshell-opencode-anthropic --credential ANTHROPIC_API_KEY
```

The profile uses the same placeholder-safe inference pattern as the other
OpenCode backends.

Smoke test by launching OpenCode with this provider and selecting an Anthropic
model supported by the image configuration.
