"""offline tests for the ghunt adapter: dormant until a session is handed over.

ghunt 2.x reads a creds blob from <HOME>/.malfrats/ghunt/creds.m. the handoff is the
operator's own google session, so the adapter materialises it in a throwaway home, runs the
binary against that home, and deletes it. nothing here touches the network: subprocess is
always patched.
"""

from __future__ import annotations

import pathlib
import shutil
import tempfile
import unittest
from unittest import mock

from recon.sources import ghunt

BLOB = "eyJjb29raWVzIjp7IlNJRCI6ImZha2UifX0="


class FakeProc:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


class TestStatus(unittest.TestCase):
    def test_no_binary_is_needs_key(self):
        with mock.patch.object(ghunt, "binary", return_value=None):
            status, why = ghunt.status()
        self.assertEqual(status, "needs-key")
        self.assertIn("not installed", why)

    def test_no_session_is_needs_key_and_says_what_to_set(self):
        with mock.patch.object(ghunt, "binary", return_value="/usr/bin/ghunt"), \
             mock.patch.dict(ghunt.os.environ, {}, clear=True):
            status, why = ghunt.status()
        self.assertEqual(status, "needs-key")
        self.assertIn("GHUNT_CREDS", why)

    def test_a_session_makes_it_live(self):
        with mock.patch.object(ghunt, "binary", return_value="/usr/bin/ghunt"), \
             mock.patch.dict(ghunt.os.environ, {"GHUNT_CREDS_B64": BLOB}, clear=True):
            self.assertEqual(ghunt.status()[0], "live")

    def test_creds_source_prefers_the_file(self):
        with mock.patch.dict(ghunt.os.environ, {"GHUNT_CREDS_B64": BLOB, "GHUNT_CREDS_FILE": "/tmp/x"},
                             clear=True):
            self.assertEqual(ghunt.creds_source(), "file")


class TestCredsHome(unittest.TestCase):
    def test_blob_lands_where_ghunt_looks(self):
        with mock.patch.dict(ghunt.os.environ, {"GHUNT_CREDS_B64": BLOB}, clear=True):
            home, source = ghunt.creds_home()
        try:
            creds = pathlib.Path(home, ".malfrats", "ghunt", "creds.m")
            self.assertEqual(creds.read_text(), BLOB)
            self.assertEqual(source, "blob")
        finally:
            shutil.rmtree(home, ignore_errors=True)

    def test_a_creds_file_is_copied_not_moved(self):
        with tempfile.NamedTemporaryFile("w", suffix=".m", delete=False) as handle:
            handle.write(BLOB)
            source_path = handle.name
        with mock.patch.dict(ghunt.os.environ, {"GHUNT_CREDS_FILE": source_path}, clear=True):
            home, source = ghunt.creds_home()
        try:
            self.assertEqual(source, "file")
            self.assertEqual(pathlib.Path(home, ".malfrats", "ghunt", "creds.m").read_text(), BLOB)
            self.assertTrue(pathlib.Path(source_path).exists())
        finally:
            shutil.rmtree(home, ignore_errors=True)
            pathlib.Path(source_path).unlink(missing_ok=True)

    def test_no_session_raises_rather_than_returning_a_home(self):
        with mock.patch.dict(ghunt.os.environ, {}, clear=True):
            with self.assertRaises(ghunt.SourceUnavailable):
                ghunt.creds_home()


class TestLookup(unittest.TestCase):
    def test_command_shape_home_and_parse(self):
        captured = {}

        def fake_run(cmd, **kwargs):
            captured["cmd"] = cmd
            captured["home"] = pathlib.Path((kwargs.get("env") or {})["HOME"])
            captured["creds_present"] = (captured["home"] / ".malfrats" / "ghunt" / "creds.m").is_file()
            return FakeProc(stdout="🙋 Google Account data\nEmail : t@dawg.com\nGaia ID : 107839254325107244382\n")

        with mock.patch.object(ghunt, "binary", return_value="/usr/bin/ghunt"), \
             mock.patch.dict(ghunt.os.environ, {"GHUNT_CREDS_B64": BLOB}, clear=True), \
             mock.patch.object(ghunt.subprocess, "run", side_effect=fake_run):
            result = ghunt.lookup("t@dawg.com")

        self.assertEqual(captured["cmd"][1:3], ["email", "t@dawg.com"])
        self.assertEqual(captured["cmd"][3], "--json")
        self.assertTrue(captured["creds_present"])
        self.assertEqual(result["gaia_id"], "107839254325107244382")
        self.assertTrue(result["found"])
        self.assertFalse(captured["home"].exists(), "the throwaway home is deleted after the run")

    def test_absent_account_is_a_negative_not_an_error(self):
        with mock.patch.object(ghunt, "binary", return_value="/usr/bin/ghunt"), \
             mock.patch.dict(ghunt.os.environ, {"GHUNT_CREDS_B64": BLOB}, clear=True), \
             mock.patch.object(ghunt.subprocess, "run",
                               return_value=FakeProc(stdout="[-] The target wasn't found.\n")):
            result = ghunt.lookup("nobody@example.com")
        self.assertFalse(result["found"])
        self.assertNotIn("error", result)

    def test_a_dead_session_carries_its_own_line(self):
        with mock.patch.object(ghunt, "binary", return_value="/usr/bin/ghunt"), \
             mock.patch.dict(ghunt.os.environ, {"GHUNT_CREDS_B64": BLOB}, clear=True), \
             mock.patch.object(ghunt.subprocess, "run",
                               return_value=FakeProc(returncode=1, stderr="[-] Seems like the master token is invalid.\n")):
            result = ghunt.lookup("t@dawg.com")
        self.assertIn("master token is invalid", result["error"])

    def test_without_a_session_lookup_raises_instead_of_guessing(self):
        with mock.patch.object(ghunt, "binary", return_value="/usr/bin/ghunt"), \
             mock.patch.dict(ghunt.os.environ, {}, clear=True):
            with self.assertRaises(ghunt.SourceUnavailable):
                ghunt.lookup("t@dawg.com")


class TestDormantCollection(unittest.TestCase):
    def test_collect_records_the_refusal_on_the_docket(self):
        class Docket:
            def __init__(self):
                self.blocked_calls = []

            def blocked(self, source, why):
                self.blocked_calls.append((source, why))

        docket = Docket()
        with mock.patch.object(ghunt, "binary", return_value=None):
            ghunt.collect(docket, "tyler")
        self.assertEqual(docket.blocked_calls[0][0], "ghunt")
        self.assertIn("not installed", docket.blocked_calls[0][1])


if __name__ == "__main__":
    unittest.main()
