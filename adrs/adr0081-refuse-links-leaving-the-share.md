---
status: accepted
date: 2026-12-22
topics:
  - launcher
  - skills
  - security
---

# 81. Refuse links that leave the share, and show the whole configuration

## Context

Skills and instructions are copied into the sandbox with symlinks followed
([ADR-0038](adr0038-user-skill-snapshots.md)), because users link skills between
collections. [ADR-0058](adr0058-untrusted-working-directory-config.md) kept that and
made trust in the configuration the gate. Trust covers the configuration file, not the
files it names. When a source is inside the shared directory, an agent can add a link
to a host file, and the next launch copies that file into the sandbox.

The trust prompt itself had two gaps. It printed values as they were, so line breaks
and terminal codes could add or hide lines, and it left out the inline instructions,
agent, model and effort. The file was also read twice, once to parse and once to hash,
so an agent in another sandbox could swap it in between.

Options for links: refuse all of them (breaks linked collections), or refuse only
those an agent could have created.

## Decision

- We will refuse a skill or instruction path when a link located in the shared
  directory leads outside it. This covers links inside a source, a source that is
  itself a link, and links outside the share that pass through one inside it. Other
  links stay allowed.
- The trust prompt will show every setting in the file, as JSON in ASCII.
- The launcher will read the configuration once, and parse and hash the same bytes.

## Consequences

- A project skill that links to a file elsewhere on the host stops the launch. The
  error names the link; the fix is a copy or a source outside the share.
- The check knows only the current share. It does not cover links that an agent
  planted in a directory shared by an earlier launch, or launches with `--no-share`.
- The check and the copy are separate steps. An agent in another running sandbox that
  shares the same directory could swap a file between them.
- A `kubeconfig` inside the share can still be a link to another kubeconfig.
- Files the configuration names are still not part of the hash.

## References

- [Launcher](../src/exoshell/launcher.py)
- [User skills](../docs/guide/skills.md)
- [Threat model](../THREAT_MODEL.md)
