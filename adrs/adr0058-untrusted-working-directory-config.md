---
status: accepted
date: 2026-12-21
topics:
  - launcher
  - security
---

# 58. Treat a working-directory configuration as untrusted until the user trusts it

> Amended by [ADR-0081](adr0081-refuse-links-leaving-the-share.md): links that leave the
> share are refused, and the trust prompt shows every setting.

## Context

[ADR-0034](adr0034-launcher-config-discovery.md) selects the caller's
`.exoshell.local.toml` before user and system configuration. A cloned repository
can ship such a file. The launcher then runs with settings the repository author
chose: `host_share` (mounted read-write, including `$HOME` or `/`), `kubeconfig`
(any host file, mounted into the sandbox), `policy`, `image`, `providers`, and
`skills` and `instructions` (copied from the host with symlinks followed). A
permissive policy, a broad share, or a host file placed in the sandbox turns a
prompt-injected agent into host access or data exfiltration, without any
sandbox escape.

Options considered: drop working-directory discovery (breaks the documented
per-project workflow), restrict the keys such a file may set (nearly every key
is sensitive), or require the user to approve the file.

## Decision

We will keep working-directory discovery but require trust for it:

- A discovered working-directory config that Git tracks is refused. A genuine
  local file is machine-specific and ignored. `--config` selects such a file
  deliberately.
- Other working-directory configs must be trusted. The launcher records the
  resolved path and the SHA-256 of the content in
  `$XDG_STATE_HOME/exoshell/trusted-configs.toml` (default
  `~/.local/state/exoshell/`, mode 0600), outside any project mount. Without a
  record it shows the security-relevant settings and asks on a terminal;
  otherwise it fails unless `--trust-config` is given. Any edit, including one
  by an agent through the project mount, requires trust again.
- `--config`, the user config, and the system config are deliberate choices and
  skip this step.
- A `host_share` equal to the home directory or one of its ancestors fails unless
  `--allow-broad-share` is passed. It is a CLI flag only, so a config cannot grant it.
- A `kubeconfig` must be at most 1 MiB of UTF-8 text with a top-level
  `clusters`, `contexts`, `users`, or `current-context` key, so the setting cannot
  mount an arbitrary host file such as an SSH key.

## Consequences

- Cloning a hostile repository and running the launcher in it no longer applies
  its settings silently.
- Files a trusted config references (policy, skills, instructions) are not part
  of the hash. A policy inside the project that the agent can write remains a
  persistence path; keep policies outside shared trees.
- Symlinks inside skill and instruction sources are still followed, because
  users rely on them. Trust is the gate.
- Scripts and CI that use a working-directory config pass `--trust-config` once
  per content change, or use `--config`.
- A trusted explicit `--config` file is not checked for tracking by Git.

## References

- [ADR-0034](adr0034-launcher-config-discovery.md)
- [ADR-0037](adr0037-optional-host-sharing.md)
- [Launcher](../src/exoshell/launcher.py)
- [Configuration guide](../docs/guide/configuration.md)
