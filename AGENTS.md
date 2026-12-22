# ExOShell

ExOShell provides reusable NVIDIA OpenShell provider profiles, sandbox policies,
images, and a launcher for coding agents. Read ARCHITECTURE.md for the mental model and
invariants, the docs for behavior, and [the customization guide](docs/customize/index.md) for extension points.

## Environment and discovery

Check `whoami` when determining whether this session runs as `sandbox` inside
OpenShell. Container builds may require the gateway host.

Use upstream documentation and source to verify OpenShell behavior
(ExOShell targets 0.1.12 exclusively; use versioned docs):

- https://docs.nvidia.com/openshell/v0.1.12/how-it-works/providers/profiles.md
- https://docs.nvidia.com/openshell/v0.1.12/how-it-works/sandboxes/runtimes.md
- https://docs.nvidia.com/openshell/v0.1.12/how-it-works/policies/schema.md
- https://docs.nvidia.com/openshell/v0.1.12/how-it-works/gateways/configuration.md
- https://github.com/ai-openshell/openshell
- https://github.com/NVIDIA/OpenShell-Community

Load `./AGENTS.local.md` if available for local specific guidance.

## Design and publication

- Keep shared configuration portable. Put organization-specific hostnames,
  provider profiles, policies, images, and model choices in a separate
  customization repository or ignored machine-local configuration.
- Use reserved example domains in public documentation. Never commit credentials,
  authenticated CLI state, private infrastructure inventories, or diagnostics.
- Prefer OpenShell capabilities and image configuration to complex wrappers.
  Consult the user about major launcher or architecture changes.
- Record major design decisions in brief ADRs. Read adrs/AGENTS.md and reference
  upstream documentation or source so decisions can be revisited as it evolves.
- Preserve license and copyright attribution.
- When fixing a failure caused by the user's host setup or state, check whether
  `exoshell doctor` could have caught it before launch. If it could, and the
  failure can recur on another machine, add a quick, read-only check that names
  the fix, plus a Troubleshooting entry. Otherwise, say why in the PR.

## Checks and tests

Use Python 3.14+ with `pip install -r requirements-dev.txt` (see CONTRIBUTING.md).
Tests need no container runtime, sudo, network, or `/workspace`, so they run
inside the ExOShell sandbox.

- Lint and format one file: `ruff check path/to/file.py` and
  `ruff format path/to/file.py`. For shell or workflow files use
  `shellcheck path/to/script.sh` or `pre-commit run --files path/to/file`.
- Run one test file or test: `python -m pytest tests/test_policy_overlays.py -k name`.
- Run everything before committing: `pre-commit run --all-files`, `mypy` and
  `python scripts/run-unit-tests.py --allow-missing-clients tests`, plus the
  suite in `.agents/skills/bump-exoshell-base-versions/tests`.
- CI fails if line coverage drops below the `fail_under` floor in `.coveragerc`.
- Type-check with `mypy` (configured in `mypy.ini`; CI requires it). Annotate new code.

## Pattern references

Add a provider: `.agents/skills/create-package-registry-provider`. Update pinned
image versions: `.agents/skills/bump-exoshell-base-versions`. Move to a new
OpenShell release: `.agents/skills/migrate-openshell-release`. For anything
else, copy the closest existing file in `provider-profiles/`, `policy-overlays/`,
or `tests/`.

## AI attribution

Commit titles must follow Conventional Commits (`type(scope): summary`); CI rejects
the pull request otherwise. Install the hook with
`pre-commit install --hook-type pre-commit --hook-type commit-msg`.

Include `Assisted-by: AGENT_NAME: MODEL_NAME MODEL_VERSION` in commit messages and pull
request descriptions, using the actual tool and model version.

## Contributing

Read CONTRIBUTING.md when you are about to contribute (commit, etc.).
