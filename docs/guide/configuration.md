# Launcher configuration

A configuration file saves you from repeating `--policy`, `--provider`, and the
other options on every launch. This page covers which file the launcher reads
and what you can put in it.

## Where the launcher looks

The launcher loads exactly one configuration file, in this priority order:

1. Explicit `--config PATH` (any filename; relative paths use the caller's
   current directory and bypass discovery).
2. `.exoshell.local.toml` in the caller's current working directory.
3. `$XDG_CONFIG_HOME/exoshell/exoshell.local.toml`, defaulting to
   `~/.config/exoshell/exoshell.local.toml` when `XDG_CONFIG_HOME` is unset,
   empty, or relative.
4. `/etc/exoshell/exoshell.local.toml`.
5. Built-in defaults: the published image, Codex, provider `exoshell-codex`, and
   no optional integrations.

Two rules account for most surprises:

- **Files are not merged.** Only the selected file is loaded. A missing key
  falls back to the built-in default, even when a lower-priority file supplies
  a value for it.
- **Discovery starts where you are, not where the launcher is.** It looks in
  the caller's current directory, never beside the launcher, inside the
  positional project, or in parent directories. (It also ignores uppercase
  filename aliases and `XDG_CONFIG_DIRS`.)

Copy `.exoshell.local.toml.example` to `.exoshell.local.toml` in a working
directory for local defaults, or to the user configuration path for defaults
across projects. A checkout config is therefore discoverable only when you run
from that checkout; to call the launcher from elsewhere, pass
`--config /path/to/checkout/.exoshell.local.toml` or move the file to the user
configuration path, adjusting its relative paths.

CLI options override the selected file. TOML paths resolve relative to the file
itself; CLI paths resolve relative to the caller's directory. Absent discovery
candidates are skipped, but an invalid, unreadable, or non-file candidate stops
the launch, as does a missing explicit `--config` file.

## Trust a working-directory configuration

A repository you clone can contain its own `.exoshell.local.toml`, and a config
decides what the sandbox can reach: which host directory is mounted writable,
which policy and image apply, which providers attach credentials, and which host
files are copied in. The launcher therefore does not apply a config found in the
current directory until you trust it:

- A file that Git tracks is refused: your own local config is ignored, so a
  tracked one came from the repository. Review it and pass it with `--config`
  if you want it.
- Otherwise the launcher shows every setting in the file, including inline
  instructions, and asks whether to trust it. Values are printed as JSON strings, so
  control characters appear as escapes such as `\n`. Scripts and CI pass `--trust-config` instead.
- Trust is stored in `~/.local/state/exoshell/trusted-configs.toml` (or under
  `$XDG_STATE_HOME`), keyed by path and content hash. Editing the file asks again.
  Files it references, such as policies and skills, are not covered by the hash.

`--config`, the user config, and `/etc` are your own choices and are not checked.

Each `--no-*` option discards the configured value for one launch rather than
replacing it: `--no-providers`, `--no-policy`, `--no-skills`, `--no-instructions`, `--no-model`,
`--no-effort`, `--no-kubeconfig`, `--no-github-host`, and `--no-gitlab-host`.

## Add personal instructions

Set either or both common keys in your launcher configuration. List files and
directories in reading order. Each directory contributes its top-level
`*.md` files sorted by filename. Files use UTF-8. The launcher adds
`instruction_text` after the last path. A one-line string also works.

```toml
instructions = ["instructions/review.md", "~/agent-guidance/"]
instruction_text = """
Run focused tests before the full suite.
Include the test commands in your handoff.
"""
```

For one launch, supply a new selection in command-line order. Either input flag
replaces both TOML settings. Use `--no-instructions` to skip both.

```bash
exoshell agent --instruction ./review.md \
  --instruction-text 'Summarize the test results.' /path/to/project
```

The launcher takes a private snapshot before creating the sandbox. Missing
sources and directories with no matching files stop the launch, and so does a link
inside the shared directory that leads outside it. The selected
agent loads the snapshot as personal guidance alongside the image defaults.
Rebuild older images before using this feature.

## Choose a policy

Select a policy with `--policy /path/to/policy.yaml` or the TOML `policy`
setting. The launcher stops before provisioning if no policy is selected or
the selected path does not exist or is not a regular file. For the portable
baseline, use `--policy builtin:policy`
([the file](https://github.com/Tojaj/ExOShell/blob/main/policies/policy.yaml)).

For trusted workloads that write to Google, GitHub or GitLab.com every day, there is
also a [permissive policy](../customize/policies.md#permissive-policy).

`builtin:NAME` selects `policies/NAME.yaml` from the ExOShell data directories:
`~/.config/exoshell`, `/etc/exoshell`, `/usr/share/exoshell`, and the installed
package. It never looks in the current directory, so a project cannot supply its own
version. Your own `~/.config/exoshell/policies/policy.yaml` replaces the bundled one.

Anything else is a path, relative to the current directory (or the configuration
file's directory). If no file is there, a relative path is also looked up in the data
directories. Absolute paths, `~` paths and paths containing `..` are used exactly as
given. A policy is still always selected explicitly.

The launcher warns when the policy, or a link leading to it, is inside the shared
directory: the project or the agent could change it for the next launch. See
[ADR-0080](https://github.com/Tojaj/ExOShell/blob/main/adrs/adr0080-builtin-policy-names.md).

Explicit `--no-policy` clears any configured policy and lets OpenShell select
one. This can select an environment or inherited image policy, if the
image contains one. OpenShell's restrictive default applies only
when no other policy source exists; see its
[default-policy documentation](https://docs.nvidia.com/openshell/how-it-works/policies/default-policy)
and [ADR-0035](https://github.com/Tojaj/ExOShell/blob/main/adrs/adr0035-explicit-launcher-policy-selection.md).

[Policy overlays](../customize/overlays.md) change the network rules of a running
sandbox. Reverting them restores the policy it was created with.

## Compose providers

Providers in the common `providers` array are attached to every agent;
providers under `[agents.<agent>]` are added for that agent only:

```toml
agent = "codex"
providers = ["exoshell-github", "exoshell-gws"]

[agents.codex]
providers = ["exoshell-codex", "exoshell-atlassian-mcp"]

[agents.claude]
providers = ["exoshell-claude-code", "exoshell-atlassian-mcp"]

[agents.opencode]
providers = ["exoshell-opencode-openrouter", "exoshell-atlassian-mcp"]
```

CLI `--provider` options replace that composed list rather than adding to it,
so a launch that passes any `--provider` must name every instance it needs,
including the inference provider. `--no-providers` attaches none.

## Debug the selection

Pass `-v` or `--verbose`:

```bash
exoshell agent --verbose /path/to/project
```

The runner reports the absolute selected config path, or that built-in defaults
are in use, followed by the effective launcher settings on stderr. These values
include CLI overrides, the composed provider list, and resolved host and
container paths. Unset values appear as `null`. The config path is reported
before loading the file; effective settings appear after successful validation
and before image checks and sandbox creation. Verbosity is a launcher option;
flags after `--` are passed to the agent.
