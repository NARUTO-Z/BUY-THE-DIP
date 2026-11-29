import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from test_market import ROOT
from package_public import PUBLIC_FILES, package
from private_access_check import assert_anonymous_denied
from probe_private_sources import ProbeBudget


class ReleaseBoundaryTest(unittest.TestCase):
    def test_public_artifact_uses_allowlist_and_rejects_private_snapshot_envelope(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "checkout"
            artifact = Path(temporary) / "artifact"
            for name in PUBLIC_FILES:
                dest = root / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes((ROOT / name).read_bytes())
            (root / "v3/assets/private.json").write_text("private-data-marker")
            (root / "v3/.env").write_text("private-key-marker")
            package(root, artifact)
            files = {str(path.relative_to(artifact)) for path in artifact.rglob("*") if path.is_file()}
            self.assertEqual(files, set(PUBLIC_FILES))
            snapshot = root / "v3/market_snapshot.json"
            snapshot.write_text(json.dumps({**json.loads(snapshot.read_text()), "scope": "private"}))
            with self.assertRaises(ValueError):
                package(root, Path(temporary) / "rejected")

    def test_access_contract_rejects_anonymous_data_and_untrusted_redirect(self):
        origin = "https://app.example.workers.dev"
        team = "team.cloudflareaccess.com"
        request = Mock(side_effect=[(302, f"https://{team}/cdn-cgi/access/login/app"), (403, ""), (401, "")])
        assert_anonymous_denied(origin, team, request)
        self.assertEqual(request.call_args_list[1].args, (origin + "/market_snapshot.json", "GET"))
        for response in ((200, ""), (302, "https://other.cloudflareaccess.com/cdn-cgi/access/login/app")):
            with self.assertRaises(ValueError):
                assert_anonymous_denied(origin, team, Mock(return_value=response))

    def test_free_probe_caps_requests_including_failures(self):
        fetch = Mock(side_effect=[OSError("provider unavailable"), "{}"])
        limit = ProbeBudget(2)
        with self.assertRaises(OSError):
            limit.request("https://example.test", fetch)
        self.assertEqual(limit.request("https://example.test", fetch), {})
        with self.assertRaises(ValueError):
            limit.request("https://example.test", fetch)
        self.assertEqual(fetch.call_count, 2)
