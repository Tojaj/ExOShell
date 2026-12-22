from __future__ import annotations

import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
PROFILES = sorted((ROOT / "provider-profiles").glob("provider-*.yaml"))
# ADR-0002: the GWS CLI sends its OAuth credentials in the request body, so its
# profile is the only one allowed to rewrite request bodies.
BODY_REWRITE_PROFILES = {"provider-gws-cli.yaml"}
ANTHROPIC_HOSTS = ["api.anthropic.com", "platform.claude.com"]
CLAUDE_BINARIES = ("/usr/bin/claude", "/usr/local/bin/claude", "/usr/bin/node")
# Where the base image and npm install each agent; OpenShell matches the binary that
# opens the connection. A rule that misses one of them fails only on some installs.
AGENT_BINARIES = {
    "codex": {
        "/usr/bin/codex",
        "/usr/local/bin/codex",
        "/usr/lib/node_modules/@openai/**",
    },
    "claude": {"/usr/bin/claude", "/usr/local/bin/claude"},
    "opencode": {
        "/usr/bin/opencode",
        "/usr/local/bin/opencode",
        "/usr/lib/node_modules/@opencode/cli/bin/opencode.exe",
        "/usr/lib/node_modules/@opencode/**",
    },
}


def binary_lists() -> dict[str, set[str]]:
    """The binaries of every profile and of every baseline and overlay rule."""
    found = {path.name: set(load_profile(path)["binaries"]) for path in PROFILES}
    policies = [
        *(ROOT / "policies").glob("*.yaml"),
        *(ROOT / "policy-overlays").glob("*.yaml"),
    ]
    for path in policies:
        for name, rule in load_profile(path)["network_policies"].items():
            found[f"{path.name}:{name}"] = {item["path"] for item in rule["binaries"]}
    return found


def load_profile(path: Path) -> dict:
    return yaml.safe_load(path.read_text())


class AgentBinaryTests(unittest.TestCase):
    def test_rules_name_every_path_of_an_agent_or_none(self) -> None:
        for source, binaries in binary_lists().items():
            for agent, expected in AGENT_BINARIES.items():
                with self.subTest(source=source, agent=agent):
                    self.assertIn(binaries & expected, (set(), expected))

    def test_shared_profiles_admit_every_agent(self) -> None:
        for source, binaries in binary_lists().items():
            agents = {name for name, own in AGENT_BINARIES.items() if own <= binaries}
            with self.subTest(source=source):
                self.assertNotEqual(len(agents), 2)


class BaselinePolicyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.policy = yaml.safe_load((ROOT / "policies/policy.yaml").read_text())
        self.network = self.policy["network_policies"]

    def test_opencode_site_uses_native_body_classification(self) -> None:
        site = self.network["opencode_site"]
        self.assertEqual(
            site["endpoints"],
            [
                {
                    "host": "opencode.ai",
                    "port": 443,
                    "protocol": "rest",
                    "enforcement": "audit",
                    "access": "full",
                }
            ],
        )
        self.assertEqual(
            site["binaries"], self.network["opencode_model_catalog"]["binaries"]
        )
        self.assertIn(
            {"path": "/usr/lib/node_modules/@opencode/cli/bin/opencode.exe"},
            site["binaries"],
        )

    def test_baseline_keeps_body_classification_and_disables_body_rewrite(self) -> None:
        for name, policy in self.network.items():
            for endpoint in policy["endpoints"]:
                with self.subTest(policy=name, host=endpoint["host"]):
                    self.assertFalse(
                        endpoint.get("allow_uninspected_credentials", False)
                    )
                    self.assertFalse(
                        endpoint.get("request_body_credential_rewrite", False)
                    )

    def test_imported_skills_directory_is_writable(self) -> None:
        # Claude's skills symlink resolves here and imports are copied into it.
        self.assertIn(
            "/sandbox/.agents/skills", self.policy["filesystem_policy"]["read_write"]
        )


def network_policies(path: str) -> dict:
    return load_profile(ROOT / path)["network_policies"]


class PermissivePolicyTests(unittest.TestCase):
    """permissive.yaml repeats the baseline, so any other difference is drift."""

    def test_only_the_intended_access_differs_from_the_baseline(self) -> None:
        baseline = load_profile(ROOT / "policies/policy.yaml")
        permissive = load_profile(ROOT / "policies/permissive.yaml")
        expected = baseline["network_policies"]
        general = expected["agent_general"]
        general["endpoints"] = [
            row for row in general["endpoints"] if row["host"] != "gitlab.com"
        ]
        expected |= network_policies("policy-overlays/github-issues-prs.yaml")
        expected |= network_policies("policy-overlays/gitlab-com-issues-mrs.yaml")
        added = {
            key: permissive["network_policies"].pop(key)
            for key in ("gitlab_com_read", "google_workspace")
        }
        self.assertEqual(permissive, baseline)
        self.assertEqual(added["gitlab_com_read"]["binaries"], general["binaries"])

    def test_gitlab_reads_match_the_provider(self) -> None:
        # Different metadata for one host makes OpenShell refuse the sandbox.
        profile = load_profile(ROOT / "provider-profiles/provider-gitlab-cli.yaml")
        entry = network_policies("policies/permissive.yaml")["gitlab_com_read"]
        self.assertEqual(entry["endpoints"], profile["endpoints"])


class GoogleAccessTests(unittest.TestCase):
    """ADR-0079: the provider reads, and only overlays or permissive.yaml write."""

    TOKEN_HOSTS = ("oauth2.googleapis.com", "accounts.google.com")
    # Reads that Google serves over POST.
    POST_READS = (
        "/freeBusy",
        "/download",
        "ByDataFilter",
        ":search",
        ":sanitizeUserPrompt",
        ":sanitizeModelResponse",
    )

    def setUp(self) -> None:
        self.profile = load_profile(ROOT / "provider-profiles/provider-gws-cli.yaml")
        self.api = {
            endpoint["host"]: endpoint
            for endpoint in self.profile["endpoints"]
            if endpoint["host"] not in self.TOKEN_HOSTS
        }

    def test_provider_only_reads(self) -> None:
        self.assertIn("gmail.googleapis.com", self.api)
        for host, endpoint in self.api.items():
            with self.subTest(host=host):
                self.assertEqual(endpoint["enforcement"], "enforce")
                if "rules" not in endpoint:
                    self.assertEqual(endpoint["access"], "read-only")
                for rule in endpoint.get("rules", []):
                    allow = rule["allow"]
                    if allow["method"] not in ("GET", "HEAD", "OPTIONS"):
                        self.assertEqual(allow["method"], "POST")
                        self.assertTrue(allow["path"].endswith(self.POST_READS))

    def test_baseline_leaves_google_apis_to_the_provider(self) -> None:
        for name, rule in network_policies("policies/policy.yaml").items():
            for endpoint in rule["endpoints"]:
                host = endpoint["host"]
                if "google" not in host:
                    continue
                with self.subTest(policy=name, host=host):
                    self.assertNotIn(host, self.api)
                    self.assertEqual(endpoint["enforcement"], "enforce")
                    if "rules" in endpoint:
                        methods = {r["allow"]["method"] for r in endpoint["rules"]}
                        self.assertEqual(methods, {"GET"})
                    else:
                        self.assertEqual(endpoint["access"], "read-only")

    def test_permissive_policy_covers_every_provider_host(self) -> None:
        entry = network_policies("policies/permissive.yaml")["google_workspace"]
        self.assertEqual({e["host"] for e in entry["endpoints"]}, set(self.api))

    def test_writes_are_enforced_for_gws_on_provider_hosts(self) -> None:
        entries = {
            "permissive": network_policies("policies/permissive.yaml")[
                "google_workspace"
            ]
        }
        for path in (ROOT / "policy-overlays").glob("google-*.yaml"):
            entries |= load_profile(path)["network_policies"]
        self.assertEqual(len(entries), 5)
        for name, entry in entries.items():
            with self.subTest(policy=name):
                self.assertEqual(
                    [item["path"] for item in entry["binaries"]],
                    self.profile["binaries"],
                )
                for endpoint in entry["endpoints"]:
                    self.assertIn(endpoint["host"], self.api)
                    self.assertEqual(endpoint["enforcement"], "enforce")

    def test_only_the_send_overlay_can_send_mail(self) -> None:
        for path in (ROOT / "policy-overlays").glob("google-*.yaml"):
            if path.name == "google-gmail-send.yaml":
                continue
            with self.subTest(overlay=path.name):
                self.assertNotIn("/send", str(load_profile(path)["network_policies"]))


class ProviderProfileTests(unittest.TestCase):
    def test_profiles_are_discovered(self) -> None:
        self.assertTrue(PROFILES)
        self.assertTrue(BODY_REWRITE_PROFILES <= {path.name for path in PROFILES})

    def test_every_profile_has_a_unique_exoshell_id(self) -> None:
        ids = [load_profile(path)["id"] for path in PROFILES]
        self.assertEqual(len(ids), len(set(ids)))
        for path, profile_id in zip(PROFILES, ids):
            with self.subTest(profile=path.name):
                self.assertTrue(profile_id.startswith("exoshell-"), profile_id)

    def test_only_allowlisted_profiles_rewrite_or_skip_inspection(self) -> None:
        for path in PROFILES:
            profile = load_profile(path)
            for endpoint in profile.get("endpoints", []):
                with self.subTest(profile=path.name, host=endpoint["host"]):
                    self.assertFalse(
                        endpoint.get("allow_uninspected_credentials", False)
                    )
                    if path.name not in BODY_REWRITE_PROFILES:
                        self.assertFalse(
                            endpoint.get("request_body_credential_rewrite", False)
                        )

    def test_header_credentials_declare_their_placement(self) -> None:
        # v0.1.8 placement hardening: static credentials must declare auth_style
        # so the supervisor resolves them only in the declared header.
        for path in PROFILES:
            if path.name in BODY_REWRITE_PROFILES:
                continue
            for credential in load_profile(path).get("credentials", []):
                with self.subTest(profile=path.name, credential=credential["name"]):
                    self.assertIn(
                        str(credential.get("auth_style", "")).lower(),
                        ("bearer", "header", "basic"),
                    )
                    self.assertTrue(str(credential.get("header_name", "")).strip())

    def test_inference_profiles_are_declared(self) -> None:
        inference = [p for p in PROFILES if load_profile(p).get("inference_capable")]
        self.assertTrue(inference)
        for path in inference:
            with self.subTest(profile=path.name):
                self.assertTrue(load_profile(path).get("credentials"))

    def assert_claude_profile(self, profile: dict) -> None:
        hosts = [endpoint["host"] for endpoint in profile["endpoints"]]
        self.assertEqual(hosts, ANTHROPIC_HOSTS)
        for endpoint in profile["endpoints"]:
            with self.subTest(host=endpoint["host"]):
                self.assertEqual(endpoint["port"], 443)
                self.assertEqual(endpoint["protocol"], "rest")
                self.assertEqual(endpoint["access"], "read-write")
                self.assertEqual(endpoint["enforcement"], "enforce")
        for binary in CLAUDE_BINARIES:
            self.assertIn(binary, profile["binaries"])

    def test_claude_code_cli_allows_api_and_platform_without_telemetry(self) -> None:
        self.assert_claude_profile(
            load_profile(ROOT / "provider-profiles/provider-claude-code-cli.yaml")
        )

    def test_claude_code_subscription_uses_setup_token_bearer(self) -> None:
        profile = load_profile(
            ROOT / "provider-profiles/provider-claude-code-subscription.yaml"
        )
        self.assert_claude_profile(profile)
        self.assertEqual(profile["id"], "exoshell-claude-code-subscription")
        self.assertTrue(profile["inference_capable"])
        self.assertEqual(len(profile["credentials"]), 1)
        credential = profile["credentials"][0]
        self.assertEqual(credential["name"], "subscription_token")
        self.assertEqual(credential["env_vars"], ["CLAUDE_CODE_OAUTH_TOKEN"])
        self.assertEqual(credential["auth_style"], "bearer")
        self.assertEqual(credential["header_name"], "Authorization")
        self.assertEqual(profile["discovery"]["credentials"], ["subscription_token"])


if __name__ == "__main__":
    unittest.main()
