# Changelog

All notable changes are recorded here. The project follows
[Semantic Versioning](https://semver.org/) and the format follows
[Keep a Changelog](https://keepachangelog.com/).

## [Unreleased]

### Changed

- Provider commands share one core in `exoshell.providers` (OpenShell gateway,
  profile definitions, refresh logic and prompting) instead of importing each
  other's helpers. No change to flags or prompts, except that Ctrl-C at a
  `providers setup` menu now aborts instead of ending the menu.

### Added

- `exoshell providers` (and `providers status`) shows imported, stale and
  credential-less providers and the command that fixes each; `--all`, `--json`
  and `--check` are available, and `exoshell doctor` reports a summary.

- `exoshell` command line with `agent`, `doctor`, `update`, `uninstall`,
  `image build`, `completion` and `providers setup|rotate|update` commands.
- Python package with layered data directories, version stamp and bash/zsh
  completion.
- Tag-driven release workflow publishing to PyPI, ghcr and GitHub releases.
