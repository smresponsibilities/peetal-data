import hashlib
import json
import unittest
import subprocess
import sys
from pathlib import Path
from scripts.distribution_packet import inventory


class DistributionPacketTest(unittest.TestCase):
    def test_pin_exact_bytes_without_exporting_source_prose_or_granting_rights(self):
        source = {"reviewDate": "2026-12-23", "sources": [
            {"id": "one", "sourceType": "museum", "title": "title not for export"},
            {"id": "two", "sourceType": "museum", "limitations": "not for export"}]}
        raw = (json.dumps(source) + "\n").encode()
        result = inventory(raw, "a" * 40)
        self.assertEqual(result["gitCommit"], "a" * 40)
        self.assertEqual(result["sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(result["bytes"], len(raw))
        self.assertEqual((result["sourceCount"], result["sourceTypes"]), (2, {"museum": 2}))
        self.assertEqual(result["rightsDecision"], "not_assessed")
        self.assertIs(result["depositAuthorized"], False)
        self.assertNotIn("not for export", json.dumps(result))

    def test_reject_empty_or_duplicate_sources(self):
        for rows in [[], [{"id": "", "sourceType": "other"}],
                     [{"id": "a", "sourceType": "one"}, {"id": "a", "sourceType": "two"}]]:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                inventory(json.dumps({"sources": rows}).encode(), "a" * 40)


    def test_cli_uses_exact_checkout_and_prints_only_the_inventory(self):
        root = Path(__file__).resolve().parents[1]
        sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
        tracked = subprocess.check_output(["git", "show", f"{sha}:data/sourcing-sources.json"], cwd=root)
        output = subprocess.check_output(
            [sys.executable, "scripts/distribution_packet.py"], cwd=root, text=True)
        self.assertEqual(json.loads(output), inventory(tracked, sha))
