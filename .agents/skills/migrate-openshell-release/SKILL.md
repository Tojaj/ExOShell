---
name: migrate-openshell-release
description: Migrate ExOShell to a newer OpenShell release (vOld to vNew). Use for exhaustive upstream inventory, ExOShell impact audit, and reviewable migration plans.
---

# Migrate ExOShell to a newer OpenShell release

Plan-only unless the user asks to implement. The only allowed write in plan
phase is a single `docs/migration-openshell-vOld-vNew-plan.md`. Do not edit
code, Dockerfiles, policies, providers, launcher, docs, or ADRs while planning.

Target stance: migrate exclusively to `vNew`. Dropping `vOld` support is
allowed. Propose trivial compat shims only. Keep shared configuration portable
(no org hostnames, secrets, or machine-local paths).

Stop and report if offline instead of inventing upstream changes. Favor
thoroughness over speed: exhaustive inventory, no sampling or truncation.

## 1. Preconditions — record, do not guess

- Confirm checkout: `git status --short --branch` and `git log --oneline -5`.
- Required tools: `rg`, `fd` (`fdfind`), `ast-grep` if available, `python3`,
  `git`.
- Record exact upstream versions: OpenShell tags/SHAs for `vOld` and `vNew`
  (`git rev-parse vOld vNew`), release URLs, docs snapshot date, and
  OpenShell-Community base SHAs. Put these in the plan header.

## 2. Sources — local first, versioned docs only

- Use the local OpenShell checkout path per `AGENTS.local.md` when available.
  Verify tags with `git rev-parse`, then use local `git log`, `git diff
  --stat`, and `git grep` — cheaper than network search.
- Fall back to network only for missing pieces. Respect API rate limits.
- Compare versioned docs for both releases via `.../vNew/llms.txt` and
  `.../vOld/llms.txt` (record snapshot date). Unversioned doc URLs are
  retired and may `404`. Map old names:
  - `sandboxes/providers-v2` → `how-it-works/providers/profiles.md`
  - `sandbox-compute-drivers` → `how-it-works/sandboxes/runtimes.md`
  - `policy-schema` → `how-it-works/policies/schema.md`
  - plus `how-it-works/gateways/configuration.md`

## 3. Context to preload first (read fully)

`ARCHITECTURE.md`, `adrs/AGENTS.md`, all `adrs/adr*.md`,
`provider-profiles/*.yaml`, `policies/policy.yaml`, `policy-overlays/*`,
`sandboxes/`, `build.sh`, Dockerfiles, image helpers, launcher plus config
discovery, `docs/reference/acceptance.md`, `docs/customize/index.md`,
`docs/get-started.md`. Note org-specific customization repos, machine-local
`.exoshell.local.toml`, and `my-policies/` only if their interfaces changed.

## 4. Upstream inventory (versioned)

For each release between `vOld..vNew`, list every change as
`version | tag/SHA/PR | breaking? | what-changed` with release URL.
Breaking means ExOShell files, gateway, launcher, policy, or profile behavior
must change to keep acceptance green. Priority: policy schema, sandbox compute
drivers, gateway options, provider body-classification, CLI flags,
lifecycle/names/labels, storage/mounts.

## 5. ExOShell audit — full surface

For each upstream change, assess impact on providers, `policies/policy.yaml`,
overlays (`exoshell policy apply` composition, `--revert` from policy revision 1,
`--base-file`), gateway setup (`userns`, bind-mount admission,
CA bundle), images/build, launcher (policy selection, providers,
skills/instructions snapshots, model/effort, `--no-share`, `--keep`, Git
identity, diagnostics), `ARCHITECTURE.md`, docs, and tests. Cite affected
`file:line` for every claim.

## 6. Workaround hunt — keep / remove / simplify

Search `rg -n "workaround|HACK|TODO|FIXME|limitation|pin|temporary|upstream bug"`
plus manual review of: pinned CLI versions, GraphQL once-per-host, body
rewrites, enumerated subdomains, Git identity via env, overlays for writes,
`allow_uninspected_credentials`, host-UID remap, CA bundle, embedded modes,
ephemeral sandboxes, admission opt-outs. Per item: verdict + upstream
fix version/SHA + reason. Uncertain items go to Open Questions, never guessed.

## 7. New capabilities — adopt / defer

Per new schema field, driver knob, classification, provider, or lifecycle
feature: `adopt/defer + why + which ExOShell file would change`.

## 8. ADR verdicts

For every ADR: `still-valid / needs-update / superseded / deprecated +
one-line reason + linked upstream change`. Propose edits only; do not edit
ADRs in plan phase.

Apply this rule:

| Situation | Recommended Action | Why |
|---|---|---|
| Upstream breaking change (e.g., library replaces an API you relied on, forcing a new wrapper pattern) | Create new ADR | The original constraints changed. You are making a new decision under new circumstances. |
| Strategic pivot (e.g., switching how you handle retries or caching due to upstream behavior) | Create new ADR | Preserves the history of why the old approach failed or became obsolete. |
| Minor tweak / typo / clarification (e.g., updating a link, fixing grammar, or adding a non-breaking note) | Update existing ADR | The core architectural decision hasn't changed, so a new record creates unnecessary noise. |

Mechanics: new ADRs `supersede` old ones (set `superseded`/`superseded-by`
plus banner, dates unchanged). Append one-line `ADR-NNNN` clarification
references to touched ADRs, dates untouched. Follow `adrs/AGENTS.md`.

## 9. Ordered migration steps

Order by dependency and risk: breaking schema/driver first, then
providers/policies/overlays, then images/launcher, then ARCHITECTURE/docs/ADRs. Per
step: files to touch, ADR/docs proposal, effort (S/M/L), risk, rollback note.

## 10. Validation — do not forget

- `python3 -m unittest discover -s tests -v` passes in the checkout.
- `openshell-gateway config preflight` clean on the gateway host. If the
  `gateway.d/` directory is absent there is nothing to audit.
- `openshell policy lint` passes offline; `openshell provider profile lint
  -f` passes for unimported profiles and reports expected `already exists`
  for imported ones (tolerated by
  `exoshell providers sync`, which refreshes only
  `description`/`endpoints`/`binaries`; credential placement needs manual
  export/edit/update).
- `policy get <sandbox> --full` shows one GraphQL per host; no
  `credential_endpoint_mismatch` in `openshell logs --tail --source sandbox`.
- Verify every credential placement assumption live (header vs body): a
  `200` with no mismatch confirms it; fix placement in the profile on
  failure, never by widening user policy.
- After rotating a provider credential, test in a fresh sandbox — retained
  sandboxes keep creation-time placeholders.
- Inference smokes per backend (unknown + valid placeholders, no secret
  printing); `gh`/`glab` auth + `git ls-remote` over HTTPS.
- Overlay apply/revert including unannotated `--base-file` case;
  `--no-policy` delegates explicitly.
- Identity (`sandbox`, `/sandbox`, `/workspace`), skills/instructions imports
  plus markers, `--no-share`, `--keep` vs default cleanup, recreate removes
  history. `./build.sh` succeeds and `scripts/check-image-identity.py` passes.
- Update `TARGET_OPENSHELL` in `src/exoshell/compat.py`, which `exoshell doctor`
  compares against.

## 11. Open Questions

Isolate uncertain items only, with investigation plan instead of guesses.

## Acceptance

- [ ] Upstream SHAs recorded; every breaking claim cites
  `tag/SHA + doc URL + file:line`
- [ ] Every breaking change triaged; workaround and capability lists have
  per-item verdicts
- [ ] All ADRs have a verdict row
- [ ] Steps are dependency-risk ordered with effort/risk/rollback
- [ ] Validation maps to unittest + CLI lint + builds + acceptance smokes
- [ ] Uncertainties isolated in Open Questions
- [ ] Only the migration plan file written; no other repo edits
