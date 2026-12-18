from __future__ import annotations

import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


class InferencePolicyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.network = yaml.safe_load((ROOT / "policies/policy.yaml").read_text())[
            "network_policies"
        ]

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

    def test_inference_profiles_use_native_classification_without_body_rewrite(
        self,
    ) -> None:
        for name in (
            "codex-cli",
            "claude-code-cli",
            "claude-code-subscription",
            "opencode-openai",
            "opencode-anthropic",
            "opencode-openrouter",
        ):
            with self.subTest(profile=name):
                profile = yaml.safe_load(
                    (ROOT / f"provider-profiles/provider-{name}.yaml").read_text()
                )
                for endpoint in profile["endpoints"]:
                    self.assertFalse(
                        endpoint.get("allow_uninspected_credentials", False)
                    )
                    self.assertFalse(
                        endpoint.get("request_body_credential_rewrite", False)
                    )
                # v0.1.8 placement hardening: static credentials must declare
                # auth_style so the supervisor knows the request location.
                # Bearer/header profiles resolve only in the declared header;
                # without placement metadata only Authorization (or explicit
                # body/WebSocket rewrite) is allowed.
                for cred in profile.get("credentials", []):
                    self.assertIn("auth_style", cred)
                    style = str(cred.get("auth_style", "")).lower()
                    self.assertIn(style, ("bearer", "header", "basic"))
                    if style in ("bearer", "header", "basic"):
                        self.assertTrue(str(cred.get("header_name", "")).strip())

    def test_claude_code_cli_allows_api_and_platform_without_telemetry(self) -> None:
        profile = yaml.safe_load(
            (ROOT / "provider-profiles/provider-claude-code-cli.yaml").read_text()
        )
        hosts = [endpoint["host"] for endpoint in profile["endpoints"]]
        self.assertEqual(hosts, ["api.anthropic.com", "platform.claude.com"])
        for endpoint in profile["endpoints"]:
            with self.subTest(host=endpoint["host"]):
                self.assertEqual(endpoint["port"], 443)
                self.assertEqual(endpoint["protocol"], "rest")
                self.assertEqual(endpoint["access"], "read-write")
                self.assertEqual(endpoint["enforcement"], "enforce")
        self.assertIn("/usr/bin/claude", profile["binaries"])
        self.assertIn("/usr/local/bin/claude", profile["binaries"])
        self.assertIn("/usr/bin/node", profile["binaries"])

    def test_claude_code_subscription_uses_setup_token_bearer(self) -> None:
        profile = yaml.safe_load(
            (
                ROOT / "provider-profiles/provider-claude-code-subscription.yaml"
            ).read_text()
        )
        self.assertEqual(profile["id"], "exoshell-claude-code-subscription")
        self.assertTrue(profile["inference_capable"])
        self.assertEqual(len(profile["credentials"]), 1)
        credential = profile["credentials"][0]
        self.assertEqual(credential["name"], "subscription_token")
        self.assertEqual(credential["env_vars"], ["CLAUDE_CODE_OAUTH_TOKEN"])
        self.assertEqual(credential["auth_style"], "bearer")
        self.assertEqual(credential["header_name"], "Authorization")
        self.assertEqual(profile["discovery"]["credentials"], ["subscription_token"])
        hosts = [endpoint["host"] for endpoint in profile["endpoints"]]
        self.assertEqual(hosts, ["api.anthropic.com", "platform.claude.com"])
        for endpoint in profile["endpoints"]:
            with self.subTest(host=endpoint["host"]):
                self.assertEqual(endpoint["port"], 443)
                self.assertEqual(endpoint["protocol"], "rest")
                self.assertEqual(endpoint["access"], "read-write")
                self.assertEqual(endpoint["enforcement"], "enforce")
        self.assertIn("/usr/bin/claude", profile["binaries"])
        self.assertIn("/usr/local/bin/claude", profile["binaries"])
        self.assertIn("/usr/bin/node", profile["binaries"])


if __name__ == "__main__":
    unittest.main()
