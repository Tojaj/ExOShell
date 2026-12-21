# Update provider profiles

After updating ExOShell, run `exoshell providers update` to apply its profile
changes to profiles already imported into your gateway. Pulling or installing a
new version does not update those live definitions, and
`openshell provider profile import` is create-only.

## Prerequisites

Run the command **on the gateway host**. It requires the `openshell` CLI
configured for the intended gateway. Definitions come from the ExOShell data
directories (your `~/.config/exoshell/provider-profiles/` first, then the
system and bundled ones), or from `--profile-dir`.

The profiles must already be imported. For a new integration, follow its
[setup guide](index.md) to import the profile and create a provider instance
first.

## Choose profiles to update

Refresh every imported profile that has a matching definition:

```bash
exoshell providers update
```

Or select one or more **profile IDs**, rather than provider instance names or
YAML filenames:

```bash
exoshell providers update exoshell-github-cli
exoshell providers update exoshell-npm-registry-ro exoshell-go-modules-ro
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
exoshell providers update --yes exoshell-npm-registry-ro
```

Use `--check` to only report: it prints the diffs, changes nothing, and exits
with status 1 if any profile is out of date. That suits scripts and reminders.

## What changes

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
