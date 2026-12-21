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

An upgrade can leave two things behind: the local image (built over the base
image for the matching version) and the provider profiles already imported into
your gateway. Repeat both with one command:

```bash
exoshell update
```

It asks before each step; `--yes` skips the questions (provider diffs are still
printed), and `--no-image` or `--no-providers` skips a step. The steps are the
same as running `exoshell image build` and `exoshell providers update` yourself.
`update` rebuilds only the default image; if you built a customized one, rerun
`exoshell image build` with your `--base-image` and `--tag`.

If you skip this, the launcher reminds you on stderr once it sees that the image
or profiles were last handled by an older version:

```text
exoshell: notice: local image and provider profiles predate ExOShell 1.2.0; run `exoshell update`
```

## What is recorded

ExOShell keeps one small file, `~/.local/state/exoshell/stamp.toml` (or under
`$XDG_STATE_HOME`), with the version that last built the default image and the
version that last left all profiles up to date. A missing file is fine: nothing
is reported until a step has run once. Deleting the file only silences the
reminder.

Upgrading OpenShell itself follows the [upgrade guides](../reference/upgrade-openshell-0.1.12.md).
