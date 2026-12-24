import copy
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import audit_sources


class AuditDigestTests(unittest.TestCase):
    def sample_report(self):
        return {
            "checkedAt": "2026-12-24T05:20:00+00:00",
            "uniqueUrls": 3,
            "availabilityCounts": {
                "responded": 1,
                "http-error": 1,
                "challenge-or-restricted": 1,
            },
            "results": [
                {"url": "https://example.gov/ok", "status": 200, "availability": "responded", "contentVerified": False},
                {"url": "https://example.gov/missing", "status": 404, "availability": "http-error", "contentVerified": False},
                {"url": "https://example.gov/challenge", "status": 200, "availability": "challenge-or-restricted", "contentVerified": False},
            ],
            "notice": "HTTP availability is not factual verification.",
        }

    def sample_links(self):
        return {
            "https://example.gov/missing": [
                {"dataset": "world-clusters.json", "record": "example", "field": "sources[0]"},
            ],
            "https://example.gov/challenge": [
                {"dataset": "peetal-clusters.json", "record": "sample", "field": "sources[1]"},
                {"dataset": "sourcing-sources.json", "record": "source-x", "field": "sources"},
            ],
        }

    def sample_reviews(self):
        return [
            {"dataset": "world-clusters.json", "record": "stale", "field": "reviewed", "date": "2026-01-01"},
            {"dataset": "peetal-clusters.json", "record": "fresh", "field": "reviewed", "date": "2026-12-20"},
        ]

    def test_digest_groups_by_record_and_preserves_previous_checks(self):
        previous = {
            "https://example.gov/missing": {
                "checkedAt": "2026-12-23T05:20:00+00:00",
                "availability": "responded",
                "status": 200,
            }
        }

        digest = audit_sources.build_digest(
            self.sample_report(), self.sample_links(), self.sample_reviews(), previous
        )

        self.assertEqual([item["url"] for item in digest["httpErrors"]], ["https://example.gov/missing"])
        self.assertEqual([item["url"] for item in digest["challengePages"]], ["https://example.gov/challenge"])
        self.assertEqual(digest["httpErrors"][0]["previousCheck"]["availability"], "responded")
        self.assertEqual(digest["staleReviews"][0]["ageDays"], 357)
        self.assertFalse(digest["factsChanged"])
        keys = {f"{item['dataset']}#{item['record']}" for item in digest["sourceRecords"]}
        self.assertEqual(keys, {
            "world-clusters.json#example",
            "peetal-clusters.json#sample",
            "sourcing-sources.json#source-x",
            "world-clusters.json#stale",
        })

        rendered = audit_sources.render_digest(digest)
        for heading in ("## By source record", "## Stale review dates", "## HTTP errors", "## Challenge pages"):
            self.assertIn(heading, rendered)
        self.assertIn("previous check 2026-12-23T05:20:00+00:00: responded", rendered)
        self.assertIn("data/world-clusters.json#example", rendered)
        self.assertIn("data/sourcing-sources.json#source-x", rendered)

    def test_history_keeps_last_check_and_bounds_entries(self):
        with tempfile.TemporaryDirectory() as temp:
            history_path = Path(temp) / "history.json"
            report = self.sample_report()
            first_previous = audit_sources.previous_checks(history_path)
            self.assertEqual(first_previous, {})
            audit_sources.record_history(history_path, report)
            stored = audit_sources.previous_checks(history_path)
            self.assertEqual(stored["https://example.gov/missing"]["availability"], "http-error")

            second_report = copy.deepcopy(report)
            second_report["checkedAt"] = "2026-12-25T05:20:00+00:00"
            second_report["results"][1]["availability"] = "responded"
            second_report["results"][1]["status"] = 200
            previous = audit_sources.previous_checks(history_path)
            self.assertEqual(previous["https://example.gov/missing"]["availability"], "http-error")
            audit_sources.record_history(history_path, second_report)
            for _ in range(audit_sources.HISTORY_LIMIT + 5):
                audit_sources.record_history(history_path, second_report)
            history = audit_sources.json.loads(history_path.read_text(encoding="utf-8"))
            self.assertEqual(len(history["checks"]["https://example.gov/missing"]), audit_sources.HISTORY_LIMIT)


if __name__ == "__main__":
    unittest.main()
