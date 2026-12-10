"""Контракт холодной установки Activepieces без Docker и внешней сети."""

import contextlib
import importlib.util
import io
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("ap_setup", ROOT / "scripts/ap_setup.py")
setup = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(setup)


class BootstrapActivepiecesTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(setup.time, "sleep"))
        self.log = io.StringIO()
        self.enterContext(contextlib.redirect_stderr(self.log))

    def test_wait_for_api_and_flags_before_authentication(self):
        with patch.object(setup, "request", side_effect=[
            (503, {}), (200, {}), (502, {}), (200, {}), (200, {
                "PUBLIC_URL": "https://automation.example.test",
                "WEBHOOK_URL_PREFIX": "https://automation.example.test/api/v1/webhooks",
            }),
        ]) as http:
            self.assertFalse(setup.wait_for_api())
        self.assertEqual([c.args[0] for c in http.call_args_list], ["/health", "/health", "/flags", "/flags", "/flags"])
        self.assertIn("HTTP 503", self.log.getvalue())
        self.assertIn("BAD_RESPONSE", self.log.getvalue())

    def test_existing_platform_is_not_uninitialized(self):
        with patch.object(setup, "request", side_effect=[(200, {}), (200, {
            "PUBLIC_URL": "https://automation.example.test",
            "WEBHOOK_URL_PREFIX": "https://automation.example.test/api/v1/webhooks",
            "USER_CREATED": True,
        })]):
            self.assertTrue(setup.wait_for_api())

    def test_signup_only_on_uninitialized_platform_and_reconcile_timeout(self):
        session = {"token": "test-session", "projectId": "test-project"}
        with patch.object(setup, "request", side_effect=[
            (401, {"code": "INVALID_CREDENTIALS"}), (0, {}), (200, session),
        ]) as http:
            self.assertEqual(setup.login(user_created=False), ("test-session", "test-project"))
        self.assertEqual([c.args[0] for c in http.call_args_list], [
            "/authentication/sign-in", "/authentication/sign-up", "/authentication/sign-in",
        ])
        with patch.object(setup, "request", return_value=(401, {"code": "INVALID_CREDENTIALS"})) as http:
            with self.assertRaises(setup.SetupError):
                setup.login(user_created=True)
        self.assertEqual(http.call_count, 1)

    def test_install_only_pinned_webhook_and_reconcile_lost_response(self):
        name, version = "@activepieces/piece-webhook", "0.1.45"
        path = f"/pieces/{name}?version={version}"
        metadata = {"name": name, "version": version, "triggers": {"catch_webhook": {}}}
        with patch.object(setup, "request", side_effect=[
            (404, {}), (0, {"code": "TIMEOUT"}), (200, metadata),
        ]) as http:
            setup.ensure_pieces("test-session", version)
        self.assertEqual([c.args[0] for c in http.call_args_list], [path, "/pieces", path])
        self.assertEqual(http.call_args_list[1].args[1], {
            "scope": "PLATFORM", "packageType": "REGISTRY", "pieceName": name, "pieceVersion": version,
        })
        self.assertIn("HTTP 000", self.log.getvalue())

    def test_existing_exact_webhook_reused_and_wrong_version_rejected(self):
        metadata = {"name": "@activepieces/piece-webhook", "version": "0.1.45", "triggers": {"catch_webhook": {}}}
        with patch.object(setup, "request", return_value=(200, metadata)) as http:
            setup.ensure_pieces("test-session", "0.1.45")
            self.assertEqual(http.call_count, 1)
        with patch.object(setup, "request", return_value=(200, {**metadata, "version": "0.1.46"})) as http:
            with self.assertRaisesRegex(setup.SetupError, "BAD_RESPONSE"):
                setup.ensure_pieces("test-session", "0.1.45")
            self.assertEqual(http.call_count, 1)

    def test_after_install_wait_for_exact_metadata_without_installing_again(self):
        metadata = {"name": "@activepieces/piece-webhook", "version": "0.1.45", "triggers": {"catch_webhook": {}}}
        with patch.object(setup, "request", side_effect=[(404, {}), (201, {}), (404, {}), (200, metadata)]) as http:
            setup.ensure_pieces("test-session", "0.1.45")
        self.assertEqual(sum(c.args[0] == "/pieces" for c in http.call_args_list), 1)

    def test_retry_import_and_publish_but_keep_flow_id_and_annotations(self):
        flow_id = "mockFlowIdentifier123"
        definition = {
            "displayName": "test new name", "notes": [{"content": "test note"}],
            "trigger": {"settings": {"pieceVersion": "0.1.45", "input": {"authFields": {"headerValue": "PLACEHOLDER"}}}},
        }
        with patch.object(setup, "request", side_effect=[
            (200, {"data": [{"id": flow_id, "displayName": "test legacy name"}]}),
            (503, {}), (200, {}), (429, {}), (200, {}),
        ]) as http:
            self.assertEqual(setup.ensure_flow(
                "test-session", "test-project", "notify", "test legacy name", "PLACEHOLDER",
                "RFA_WEBHOOK_SECRET", definition=definition,
            ), flow_id)
        mutations = http.call_args_list[1:]
        self.assertEqual([c.args[1]["type"] for c in mutations], [
            "IMPORT_FLOW", "IMPORT_FLOW", "LOCK_AND_PUBLISH", "LOCK_AND_PUBLISH",
        ])
        self.assertTrue(all(c.args[0] == f"/flows/{flow_id}" for c in mutations))
        self.assertEqual(mutations[0].args[1]["request"]["notes"], definition["notes"])
        self.assertEqual(mutations[0].args[1]["request"]["trigger"]["settings"]["pieceVersion"], "0.1.45")

    def test_fatal_error_logs_status_and_safe_description_not_response_body(self):
        with patch.object(setup, "request", return_value=(403, {
            "code": "AUTHORIZATION", "message": "sensitive-marker", "params": {"value": "sensitive-marker"},
        })):
            with self.assertRaises(setup.SetupError) as error:
                setup.login(user_created=True)
        output = str(error.exception) + self.log.getvalue()
        self.assertIn("HTTP 403", output)
        self.assertIn("AUTHORIZATION", output)
        self.assertNotIn("sensitive-marker", output)


if __name__ == "__main__":
    unittest.main()
