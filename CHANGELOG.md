# Changelog

All notable changes are recorded here. The project follows
[Semantic Versioning](https://semver.org/) and the format follows
[Keep a Changelog](https://keepachangelog.com/).

## [Unreleased]

### Changed

- Provider commands share one core in `exoshell.providers` (OpenShell gateway,
  profile definitions, refresh logic and prompting) instead of importing each
  other's helpers.

### Added

- `exoshell providers sync` replaces `providers update` (same diff, widening warning,
  `--check` and `-y`); `providers rotate` accepts instance names and `-y`, lists
  every instance with stored credentials, and no longer has `--all`.

- `exoshell providers add` imports profiles as needed and creates provider
  instances; it replaces `providers setup` and adds `--name` and `-y/--assume-yes`
  (secrets from the environment only). `setup --only-import|--only-create` are gone.

- `exoshell providers` (and `providers status`) shows imported, stale and
  credential-less providers and the command that fixes each; `--all`, `--json`
  and `--check` are available, and `exoshell doctor` reports a summary.

- `exoshell` command line with `agent`, `doctor`, `update`, `uninstall`,
  `image build`, `completion` and `providers` (status), `providers add|rotate|sync` commands.
- Python package with layered data directories, version stamp and bash/zsh
  completion.
- Tag-driven release workflow publishing to PyPI, ghcr and GitHub releases.
