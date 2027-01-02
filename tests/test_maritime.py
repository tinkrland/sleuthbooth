"""the maritime door: the e2b base path, the refusal without a token, and the venv on PATH."""

from __future__ import annotations

import os
import unittest
from types import SimpleNamespace
from unittest import mock

from recon import maritime


class TestStatus(unittest.TestCase):
    def test_no_token_is_a_named_refusal(self):
        with mock.patch.dict(os.environ, {"MARITIME_TOKEN": "", "MARITIME_SANDBOX": ""}, clear=False):
            status, why = maritime.status()
        self.assertEqual(status, "needs-key")
        self.assertIn("MARITIME_TOKEN", why)

    def test_a_token_without_a_sandbox_says_so(self):
        with mock.patch.dict(os.environ, {"MARITIME_TOKEN": "tok", "MARITIME_SANDBOX": ""}, clear=False):
            status, why = maritime.status()
        self.assertEqual(status, "needs-key")
        self.assertIn("MARITIME_SANDBOX", why)

    def test_a_token_and_a_sandbox_are_live_and_name_the_bridge(self):
        with mock.patch.dict(os.environ, {"MARITIME_TOKEN": "tok", "MARITIME_SANDBOX": "sbx-1"},
                             clear=False):
            status, why = maritime.status()
        self.assertEqual(status, "live")
        self.assertIn("maritime.sh/e2b", why)


class TestRun(unittest.TestCase):
    def _fake_sandbox(self, stdout="ok\n", code=0):
        box = SimpleNamespace(commands=SimpleNamespace(
            run=lambda cmd, timeout=None: SimpleNamespace(stdout=stdout, stderr="", exit_code=code)))
        return box

    def test_the_domain_is_the_e2b_bridge_and_the_venv_leads_the_path(self):
        seen = {}

        def connect(sandbox_id):
            seen["sandbox"] = sandbox_id
            seen["domain"] = os.environ.get("E2B_DOMAIN")
            return self._fake_sandbox("/home/user/osint/bin/maigret\n")

        fake = SimpleNamespace(connect=connect)
        env = {"MARITIME_TOKEN": "tok", "MARITIME_SANDBOX": "sbx-9"}
        with mock.patch.dict(os.environ, env, clear=False), \
             mock.patch.dict("sys.modules", {"e2b": SimpleNamespace(Sandbox=fake)}):
            out = maritime.run("command -v maigret")
        self.assertEqual(seen["sandbox"], "sbx-9")
        self.assertEqual(seen["domain"], "maritime.sh/e2b")
        self.assertEqual(out["exit_code"], 0)
        self.assertIn("maigret", out["stdout"])

    def test_no_token_raises_rather_than_silently_running_locally(self):
        with mock.patch.dict(os.environ, {"MARITIME_TOKEN": "", "MARITIME_SANDBOX": "sbx-9"},
                             clear=False):
            with self.assertRaises(RuntimeError):
                maritime.run("echo hi")


class TestToolPaths(unittest.TestCase):
    def test_a_missing_binary_is_a_dash_not_a_guess(self):
        listing = SimpleNamespace(exit_code=0, stderr="",
                                  stdout="maigret=/home/user/osint/bin/maigret\nholehe=-\n")
        with mock.patch.object(maritime, "run", return_value={"stdout": listing.stdout,
                                                              "stderr": "", "exit_code": 0,
                                                              "sandbox": "sbx-1"}):
            paths = maritime.tool_paths()
        self.assertTrue(paths["maigret"].endswith("maigret"))
        self.assertEqual(paths["holehe"], "-")
