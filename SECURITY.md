# Security policy

## Reporting a vulnerability

Report vulnerabilities privately through
[GitHub private vulnerability reporting](https://github.com/Tojaj/ExOShell/security/advisories/new).
Please do not open a public issue or pull request for an unfixed vulnerability.

Include the affected commit or image tag, what an attacker needs (for example a
malicious repository, a prompt-injected agent, or a hostile config), what they
gain, and steps to reproduce. You will get an acknowledgement, and we will
coordinate a fix and disclosure with you.

## Supported versions

ExOShell has no releases yet. Only the latest `main` is supported, along with
the `:main` base image published from it.

## Scope

What ExOShell defends against, and what it does not, is described in the
[threat model](THREAT_MODEL.md). Weaknesses in OpenShell, Podman, or the coding
agents themselves belong to those projects; report them upstream. Tell us as
well if ExOShell's configuration makes them exploitable.
