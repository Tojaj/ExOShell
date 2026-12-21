# Manage providers

Four commands cover the life of a provider after the first look at
`exoshell providers` ([status](index.md#check-provider-status)):

| Command | Does |
| --- | --- |
| `exoshell providers add` | Imports a profile if needed and creates an instance ([Get started](../get-started.md), [Provider lifecycle](index.md#provider-lifecycle)). |
| `exoshell providers rotate` | Replaces credentials stored in existing instances ([below](#rotate-provider-secrets)). |
| `exoshell providers sync` | Brings imported profiles up to date with ExOShell's definitions, and refreshes OAuth access tokens ([below](#sync-provider-profiles)). |
| `exoshell providers remove` | Deletes provider instances, revoking OAuth authorization where one is stored ([Atlassian](atlassian.md#set-up-the-provider)). |

All of them run on the gateway host, work interactively, and are scriptable
with `-y` (`--yes`, `--assume-yes`): they then never prompt and take secrets
only from the environment variables a profile names.

## Sync provider profiles

After updating ExOShell, run `exoshell providers sync` to apply its profile
changes to profiles already imported into your gateway. Pulling or installing a
new version does not update those live definitions, and
`openshell provider profile import` is create-only.

### Prerequisites

Run the command **on the gateway host**. It requires the `openshell` CLI
configured for the intended gateway. Definitions come from the ExOShell data
directories (your `~/.config/exoshell/provider-profiles/` first, then the
system and bundled ones), or from `--profile-dir`.

The profiles must already be imported. For a new integration, follow its
[setup guide](index.md) to import the profile and create a provider instance
first.

### Choose profiles to sync

Refresh every imported profile that has a matching definition:

```bash
exoshell providers sync
```

Or select one or more **profile IDs**, rather than provider instance names or
YAML filenames:

```bash
exoshell providers sync exoshell-github-cli
exoshell providers sync exoshell-npm-registry-ro exoshell-go-modules-ro
```

Profiles are compared as data, so formatting differences never show up. A
profile that already matches is reported as up to date and not touched. For
each profile that really differs, the command shows a diff and asks for
confirmation. Enter `y` to apply it; pressing Enter skips that profile. If an
update adds an endpoint, a binary, or a broader access level, a
`warning: widens access` line names it, so check those before confirming.
Profiles without a matching definition are skipped. An explicitly selected
profile with a definition must also exist in the gateway, or its export fails.

Use `--yes` (also `-y` or `--assume-yes`) to skip confirmation prompts; diffs
are still printed:

```bash
exoshell providers sync --yes exoshell-npm-registry-ro
```

Use `--check` to only report: it prints the diffs, changes nothing, and exits
with status 1 if any profile is out of date. That suits scripts and reminders.

### What changes

The command exports each live profile and replaces its `description`,
`endpoints`, and `binaries` with the corresponding fields from the definition.
These fields are replaced in full, so review the diff for local gateway edits
that would be overwritten. Other live fields, including `resource_version`,
deployment metadata, credential definitions, and discovery settings, are
preserved. Empty values the gateway adds as defaults are ignored when deciding
whether a profile changed. The command runs lint before submitting the update
and tolerates the expected diagnostic that the profile ID already exists.

On 0.1.12, credential placement changes (`auth_style`, `header_name`,
`query_param`, `path_template`) are NOT applied by this command — use the manual
export/edit/update workflow for those fields and re-import via resource-version
(editing YAML alone does not update the gateway catalog; upgrade the gateway
before the supervisor for non-`Authorization` placements).

This refresh keeps existing provider instances and their stored credentials.
Changes to other profile fields need a
[manual export, edit, and update](../customize/providers.md#lint-and-import-profiles).
Profiles maintained in a separate customization repository need their own
update workflow unless matching definitions are in your user data directory or
passed with `--profile-dir`.

Updates affect **every provider instance of that profile type**, including
attached running sandboxes on their next configuration sync. OpenShell rejects
updates that would make an attached sandbox's effective policy invalid.
Profiles are updated sequentially; if a later update fails, earlier successful
updates remain applied and the command exits with status 1.

After updating, inspect an affected sandbox's effective policy:

```bash
openshell policy get <sandbox-name> --full
```

## Rotate provider secrets

Use the rotation helper to store a replacement token or API key in an existing
OpenShell provider instance. Run it in an interactive terminal on the gateway
host with Python 3.14 or newer, PyYAML, and the OpenShell CLI configured for the
intended gateway and workspace.

```bash
exoshell providers rotate
```

The menu lists every instance that stores credentials. Choose one and paste
each replacement at its hidden prompt.
Press Enter to skip a credential. For example, a GitHub token prompt updates
both aliases if the instance stores both. For Google Workspace, you can skip
the client ID and client secret and replace just the refresh token.

To include every provider in the active workspace, run:

```bash
exoshell providers rotate
```

For providers outside the bundled profiles, the helper uses the stored
credential environment variable names from OpenShell and prompts for each key
individually. Providers with no stored credentials are visible and unselectable.

Review the instance name and credential keys, then enter `y` to save. The
helper sends the values to OpenShell in the update command's environment.
Press Enter at the confirmation prompt to discard the replacements, or press
Ctrl+C before confirming to exit. After each update, the menu lets you choose
another instance or press Enter to finish.

The helper preserves existing credential expiry metadata. If a key has a
recorded expiry, use OpenShell's `--credential-expires-at` to set the new expiry
or clear it. The success message confirms that the update command completed.
To check activation in a running sandbox, use
`openshell sandbox provider status <sandbox-name> <provider-name>`.

With `-y` and instance names, `rotate` takes each new value from the
environment variable the profile names (for example `GH_TOKEN` or
`GITHUB_TOKEN`), leaves slots without one unchanged, and fails an instance that
has none; the run continues and exits 1.
