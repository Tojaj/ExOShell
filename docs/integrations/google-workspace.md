# Google Workspace OAuth

*Run these commands on the gateway host, from your ExOShell checkout: the paths
are relative to it. Blocks marked as sandbox commands run inside a sandbox.*

`exoshell-gws-cli` provides OAuth credentials to the Google Workspace CLI
(`gws`). The sandbox receives placeholders for the client ID, client secret,
and refresh token; OpenShell substitutes the secret values only in OAuth token
request bodies.

!!! warning "The access token is readable in the sandbox"
    `gws` exchanges the refresh token inside the sandbox, so Google's access token
    arrives there. It is valid for about an hour, for every scope you granted, and
    also works outside the sandbox. The policy limits what `gws` can do with it, not
    what someone else could do with a leaked copy. Authorize the host `gws` with only
    the scopes you need, read-only ones where possible.
    [Issue 95](https://github.com/Tojaj/ExOShell/issues/95) proposes keeping the token
    in the gateway.

## Set up the provider

!!! tip "Quick setup"
    `exoshell providers add exoshell-gws-cli` imports the profile and reads the
    credentials from an authorized host `gws`. The commands below are the manual
    equivalent with the `openshell` CLI.

```bash
openshell provider profile lint -f provider-profiles/provider-gws-cli.yaml
openshell provider profile import -f provider-profiles/provider-gws-cli.yaml
```

The create command reads the credentials from an already authorized host `gws`
installation:

```bash
GWS_CREDS="$(gws auth export --unmasked)"
openshell provider create --name exoshell-gws --type exoshell-gws-cli \
  --credential "GWS_CLIENT_ID=$(jq -r .client_id <<<"$GWS_CREDS")" \
  --credential "GWS_CLIENT_SECRET=$(jq -r .client_secret <<<"$GWS_CREDS")" \
  --credential "GWS_REFRESH_TOKEN=$(jq -r .refresh_token <<<"$GWS_CREDS")"
unset GWS_CREDS
```

Do not mount the host GWS configuration into the sandbox; the provider is the
only credential source. Refresh or replace the provider after reauthorizing on
the host with changed scopes.

Smoke test inside a sandbox launched with `--provider exoshell-gws`:

```bash
# inside the sandbox
gws drive files list --params '{"pageSize":1,"fields":"files(id),nextPageToken"}'
```

`gws auth status` may display placeholder values and can report a valid token
without testing a token exchange. Do not print the provider credential
environment variables.

## Allow writes

The provider lets `gws` read from the Google APIs. Creating, editing, sending and
deleting are blocked, even when the Google token permits them. Allow one area on a
running sandbox with a [policy overlay](../customize/overlays.md):

```bash
exoshell policy apply --sandbox <sandbox-name> google-calendar
exoshell policy apply --sandbox <sandbox-name> google-docs-drive google-gmail-drafts
exoshell policy apply --sandbox <sandbox-name> google-gmail-send
```

For writes in every session, see the
[permissive policy](../customize/policies.md#permissive-policy). Only `gws` can reach the
Google APIs; `curl` and scripts cannot.

A custom policy must not contain `audit` rows for `*.googleapis.com` hosts. They
conflict with the provider, and the sandbox is not created. See
[ADR-0079](https://github.com/Tojaj/ExOShell/blob/main/adrs/adr0079-google-access-through-provider-and-permissive-policy.md).

## How it works

GWS 0.22.5 uses `accounts.google.com/o/oauth2/token` through `yup-oauth2` by
default, and `oauth2.googleapis.com/token` when it selects its proxy-aware
refresh path. The profile covers both.

When using this provider, the image helper automatically writes placeholder
credentials into the launcher's `/tmp/gws` tmpfs when `GWS_CLIENT_ID`,
`GWS_CLIENT_SECRET`, and `GWS_REFRESH_TOKEN` are all non-empty. A partial set
fails startup; an absent set skips initialization. Omit the GWS provider to
skip provider-backed setup. The launcher always mounts this tmpfs, so a
provider can also be attached later, followed by a fresh process environment
and helper launch.

The provider uses request-body credential rewriting because the GWS CLI ignores
environment-variable authentication while its encrypted credentials file is
present. See [ADR 2](https://github.com/Tojaj/ExOShell/blob/main/adrs/adr0002-gws-credentials-via-provider-body-rewrite.md).
