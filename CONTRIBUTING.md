# Contributing to ExOShell

## Local checks

Use Git and Python 3.14 or newer with `venv` and pip support. From the
repository root:

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
pre-commit run --all-files --show-diff-on-failure
pre-commit run gitleaks-checkout --all-files --hook-stage manual
```

To run any `exoshell` command from the checkout without installing it, use
`bin/exoshell`, for example `bin/exoshell providers sync --check`. An editable
install (`uv tool install -e .` or `pip install -e .`) gives the real command.

Checks are configured in [`.pre-commit-config.yaml`](.pre-commit-config.yaml).
The first run downloads tools. Some hooks modify files; review the changes and
rerun until all checks pass. Keep the virtual environment active so actionlint
can find ShellCheck when checking workflow scripts.

The manual Gitleaks check scans the working tree, including untracked files;
the commit hook checks staged changes.

Optionally install the commit hooks with `pre-commit install`. To also check
commit messages locally, install the `commit-msg` hook:

```bash
pre-commit install --hook-type pre-commit --hook-type commit-msg
```

## Tests

Tests assume a Unix environment with Bash, `jq`, and `openssl`. They need no
container runtime, sudo, or network access, and never write to `/workspace`,
so they also run inside an ExOShell sandbox. With the virtual environment
active, run both suites outside pre-commit:

```bash
python scripts/run-unit-tests.py --allow-missing-clients tests
python scripts/run-unit-tests.py .agents/skills/bump-exoshell-base-versions/tests
```

`--allow-missing-clients` permits selected installed-agent tests to skip when
their required clients are unavailable. Omit it to require zero skips.

The runner uses pytest, which `requirements-dev.txt` installs and the
ExOShell base image ships, so agents can run the suite inside a sandbox
without PyPI access. Pass extra pytest arguments after `--`, for example
`python scripts/run-unit-tests.py tests -- -k policy -x`. Running
`python -m pytest tests` directly also works but does not check skips.
Add `-- -n auto` to run the tests in parallel, as CI does (this needs
`pytest-xdist`, which the image does not ship).

Mark tests that use the image's agent CLIs or startup scripts with
`pytest.mark.image`; only those also run inside the built image in CI
([ADR-0075](adrs/adr0075-faster-ci-without-caches.md)).

Run `mypy` to type-check the non-test Python (configured in `mypy.ini`,
required by CI and shipped in the base image). Functions must be fully
annotated.

CI runs the tests on Python 3.14, the version in the ExOShell base image, and
reports line coverage in the job summary. To see it locally:

```bash
python -m coverage run scripts/run-unit-tests.py --allow-missing-clients tests
python -m coverage combine && python -m coverage report
python -m coverage html --directory coverage-html  # then open coverage-html/index.html
```

On GitHub, open the workflow run from the pull request checks and download the
`coverage-html` artifact (kept for 7 days) for the same browsable report.

`coverage report` fails below the `fail_under` floor in `.coveragerc`. Raise
the floor when coverage grows; do not lower it to land a change.

On a gateway host with OpenShell 0.1.12, also run `openshell policy lint`
for `policies/policy.yaml` and `openshell provider profile lint -f` for
changed profiles (offline preflight for placement, websocket, symlink, and
IP-literal errors).

CI uses prebuilt actionlint and gitleaks binaries, pinned in `ci.yaml` to the same
versions as `.pre-commit-config.yaml`. The `bump-exoshell-base-versions` skill
reports new releases and updates both files.

See the [CI workflow](.github/workflows/ci.yaml) for hosted checks and
[ADR-0045](adrs/adr0045-unprivileged-first-phase-ci.md) for CI design decisions.

## Documentation

User guides live in `docs/`; edit them there rather than duplicating setup in
the README or the legacy provider/customization entry points. Keep the
specification and ADRs in the repository. Use relative links within `docs/`
and full GitHub links for source files outside it.

With a virtual environment active:

```bash
python -m pip install -r requirements-docs.txt
zensical serve
# Production validation (also runs on documentation pull requests):
zensical build --clean --strict
```

Open the local URL printed by `zensical serve`. Check light/dark mode, narrow
screens, navigation, search, and code tabs when changing layout. Generated
`site/` and `.cache/` content is ignored. Navigation is in `zensical.toml`;
local page labels match their H1 headings, except section index pages, which
are labeled "Overview".

The [Documentation workflow](.github/workflows/docs.yaml) validates pull
requests and publishes pushes to `main` at <https://tojaj.github.io/ExOShell/>.
On pull requests, the built site is also uploaded as the
`docs-preview-pr-<number>` workflow artifact: open the workflow run from the
pull request checks, download the artifact under Artifacts, unzip it, and serve
it locally (for example with `python3 -m http.server --directory
<unzipped-artifact>`), then open the printed URL.
Automatic runs are limited to changes in `docs/**`, `zensical.toml`,
`requirements-docs.txt`, or the documentation workflow itself. General CI
still runs on every pull request. Manual documentation runs remain available.
For the initial publication, select **Settings → Pages → Build and deployment
→ Source → GitHub Actions** in the GitHub repository, then run the workflow on
`main` (or push a matching change). Forks must update `site_url` and repository links
before publishing to their own Pages site. No custom domain is required.

### Dependency updates

Keep Zensical pinned in `requirements-docs.txt`. Once
[the Dependabot configuration](.github/dependabot.yml) reaches the default
branch, Dependabot checks monthly for Zensical updates and opens at most one
version-update PR at a time. A seven-day release cooldown satisfies the
repository's security lint. Only Zensical is included; development dependencies,
pre-commit hooks, and GitHub Actions are outside this update configuration.

Updates require manual review and merging. Require a successful strict build
and preview the site with the proposed version before merging, including
navigation, search, light/dark mode, narrow screens, and code tabs.

## Releasing

One-time setup: add a pending trusted publisher on PyPI for project `exoshell`
(owner `Tojaj`, repository `ExOShell`, workflow `release.yaml`, environment
`pypi`) and create the GitHub environment `pypi`.

For each release:

1. Open a release PR that sets `__version__` in `src/exoshell/__init__.py` to
   the final `X.Y.Z` and moves the `CHANGELOG.md` entries under that version.
2. Merge it, then tag the merge commit and push the tag: `git tag vX.Y.Z` and
   `git push origin vX.Y.Z`.
3. Watch the `release` workflow. It checks the tag against the version
   (`scripts/check-release-version.py`), builds and smoke-tests the wheel,
   pushes the `X.Y.Z` and `latest` images, publishes to PyPI, and creates the
   GitHub release. The image and the distributions get build provenance. See
   [ADR-0067](adrs/adr0067-release-workflow-and-versioning.md) and
   [ADR-0083](adrs/adr0083-separate-publishing-jobs.md).

The release build uses only tools locked in `requirements-release.txt`. To update one,
edit `requirements-release.in` and run the command at its top.

A published PyPI version cannot be replaced; fix forward with a new patch
version.

## Commit messages

- Use clear, descriptive commit messages following Conventional Commits, with
  a type such as `feat`, `fix`, `docs`, or `chore` and an optional scope such as
  `policy`, `provider`, or `runner`.
- CI checks every non-merge commit in a pull request with the same
  `conventional-pre-commit` hook, so a non-conforming message fails the
  `checks` job. Trailers such as `Assisted-by:` are fine.
- Use imperative mood: "fix" rather than "fixes".
- Keep the body concise: explain the motivation and reasoning; the diff shows
  what changed. Call out non-obvious consequences for reviewers.
- Separate the title and body with a blank line and wrap body lines at 75 columns.
