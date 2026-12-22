# Upgrade and check your setup

## Check the host

```bash
exoshell doctor
```

`doctor` checks Python, Podman, the OpenShell version and gateway, the local
image, and whether an upgrade left the image or your imported provider profiles
out of date. Failures exit with status 1 and name the fix; warnings are advice.

## Upgrade ExOShell

Upgrade the package first, with the tool you installed it with:

```bash
pipx upgrade exoshell       # or: uv tool upgrade exoshell
```

An upgrade can leave two things behind: the sandbox image for the new version
and the provider profiles already imported into your gateway. Repeat both with
one command:

```bash
exoshell update
```

It asks before each step; `--yes` skips the questions (provider diffs are still
printed), and `--no-image` or `--no-providers` skips a step. `--no-verify` pulls
the image without checking who built it. The steps are the
same as running `exoshell image pull` and `exoshell providers sync` yourself.
`update` pulls only the default image; a customized image is yours to rebuild.
It also warns when the local gateway configuration does not have the `userns`
setting below.

If you skip this, the launcher reminds you on stderr once it sees that the image
or profiles were last handled by an older version:

```text
exoshell: notice: sandbox image and provider profiles predate ExOShell 1.2.0; run `exoshell update`
```

## Moving off the local image

Earlier versions built `localhost/exoshell-local:latest`, which renumbered
`sandbox` to your host UID, and used bare `userns = "keep-id"`. The launcher now
uses the published image directly ([ADR-0070](https://github.com/Tojaj/ExOShell/blob/main/adrs/adr0070-runtime-uid-remap-with-parameterized-keep-id.md)).
Change the gateway once:

```toml
[openshell.drivers.podman]
userns = "keep-id:uid=1000,gid=1000"
```

Restart the gateway, run `exoshell update`, and check with `exoshell doctor`.
Without this change the sandbox cannot write your project files. `exoshell
image build` and the local layer are gone; remove the old image with
`podman rmi localhost/exoshell-local:latest`, and drop any
`image = "localhost/exoshell-local:latest"` line from your configuration.

## Changes that need a step from you

- **Images:** the launcher no longer checks whether an image can import skills
  and instructions. Rebuild images derived from an older base, or `--skill` and
  `--instruction` are ignored without an error. In the other direction, an older
  launcher reports the new image as lacking support; upgrade the launcher.
- **Checkout launcher:** `./run-exoshell-agent.sh` is gone. Use `bin/exoshell agent`
  from a checkout, or the installed `exoshell agent`.
- **Overlays:** `policy-overlays/apply.py` is now `exoshell policy apply`, with the
  same options. `--revert` restores the policy the sandbox was created with; pass
  `--base-file` to apply an edited policy file.
- **Google Workspace:** the provider now grants the Google APIs, read-only, and the
  baseline policy no longer lists them. Run `exoshell providers sync`. Remove rows
  for `*.googleapis.com` hosts from custom policies, or the sandbox is not created.
  For writes, apply a `google-*` overlay or select `policies/permissive.yaml`; see
  [Google Workspace](../integrations/google-workspace.md#allow-writes).
- **Atlassian:** `~/.config/openshell/atlassian-mcp-oauth.json`, written by the
  removed shell helper, is no longer read. If you still have that file, run
  `exoshell providers rotate NAME` to authorize again and then delete it: it
  holds a refresh token.

## What is recorded

ExOShell keeps one small file, `~/.local/state/exoshell/stamp.toml` (or under
`$XDG_STATE_HOME`), with the version that last built the default image and the
version that last left all profiles up to date. A missing file is fine: nothing
is reported until a step has run once. Deleting the file only silences the
reminder.

## Uninstall

Run this before removing the package, because the package no longer knows about
the things it created:

```bash
exoshell uninstall --dry-run     # list what would be removed
exoshell uninstall               # ask before each group
```

It removes, one group at a time and after asking: sandboxes the launcher created,
ExOShell provider instances (these hold stored credentials), imported ExOShell
provider profiles, the local and downloaded images, and ExOShell's state files.
`--yes` skips the questions but keeps provider instances and profiles unless you
add `--include-providers`. Your configuration in `~/.config/exoshell`, the OpenShell
gateway and Podman itself are never touched. Then remove the package:

```bash
pipx uninstall exoshell     # or: uv tool uninstall exoshell
```

## Shell completion

Add one line to your shell startup file to complete commands, options and
provider profile IDs with Tab:

```bash
eval "$(exoshell completion bash)"   # in ~/.bashrc
eval "$(exoshell completion zsh)"    # in ~/.zshrc
```

Completion reads the locally installed definitions only, so it is instant and
never calls OpenShell.

Upgrading OpenShell itself follows the [upgrade guides](../reference/upgrade-openshell-0.1.12.md).
