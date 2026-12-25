import copy
from io import BytesIO
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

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
        self.assertIn("data/world-clusters.json", rendered)
        self.assertIn("data/sourcing-sources.json", rendered)

    def test_restricted_errors_and_challenge_bodies_have_consistent_availability(self):
        for status in audit_sources.RESTRICTED_HTTP_STATUSES:
            self.assertEqual(audit_sources.availability_for(status, "Forbidden"), "challenge-or-restricted")
        self.assertEqual(audit_sources.availability_for(503, "Please verify you are human"), "challenge-or-restricted")
        self.assertEqual(audit_sources.availability_for(503, "Service unavailable"), "http-error")
        self.assertEqual(audit_sources.availability_for(200, "Access denied"), "challenge-or-restricted")

        report = self.sample_report()
        report["results"].append({
            "url": "https://example.gov/restricted",
            "status": 403,
            "availability": audit_sources.availability_for(403, "Forbidden"),
            "contentVerified": False,
        })
        report["uniqueUrls"] += 1
        report["availabilityCounts"]["challenge-or-restricted"] += 1
        digest = audit_sources.build_digest(report, self.sample_links(), self.sample_reviews())
        self.assertIn("https://example.gov/restricted", [item["url"] for item in digest["challengePages"]])
        self.assertNotIn("https://example.gov/restricted", [item["url"] for item in digest["httpErrors"]])

    def test_http_error_body_is_read_and_classified(self):
        url = "https://example.gov/blocked"
        error = audit_sources.urllib.error.HTTPError(
            url, 503, "Unavailable", {}, BytesIO(b"Please verify you are human")
        )
        opener = Mock()
        opener.open.side_effect = error

        with patch.object(audit_sources, "public_url", side_effect=lambda value: value):
            with patch.object(audit_sources.urllib.request, "build_opener", return_value=opener):
                result = audit_sources.check(url)

        self.assertEqual(result["status"], 503)
        self.assertEqual(result["availability"], "challenge-or-restricted")
        self.assertFalse(result["contentVerified"])

    def test_record_links_target_dataset_record_lines(self):
        with tempfile.TemporaryDirectory() as temp:
            data_dir = Path(temp)
            (data_dir / "world-clusters.json").write_text(
                '{\n  "clusters": [\n    {\n      "slug": "example"\n    }\n  ]\n}\n', encoding="utf-8"
            )
            (data_dir / "sourcing-sources.json").write_text(
                '{\n  "sources": [\n    {\n      "id": "source-x"\n    }\n  ]\n}', encoding="utf-8"
            )
            with patch.object(audit_sources, "DATA", data_dir):
                with patch.dict(audit_sources.os.environ, {
                    "GITHUB_REPOSITORY": "",
                    "GITHUB_SHA": "",
                }):
                    self.assertEqual(
                        audit_sources.record_link("world-clusters.json", "example"),
                        "../data/world-clusters.json#L4",
                    )
                    self.assertEqual(
                        audit_sources.record_link("sourcing-sources.json", "source-x"),
                        "../data/sourcing-sources.json#L4",
                    )
                with patch.dict(audit_sources.os.environ, {
                    "GITHUB_REPOSITORY": "owner/repo",
                    "GITHUB_SHA": "abc123",
                }):
                    self.assertEqual(
                        audit_sources.record_link("world-clusters.json", "example"),
                        "https://github.com/owner/repo/blob/abc123/data/world-clusters.json#L4",
                    )

    def test_digest_groups_international_world_record_findings(self):
        with tempfile.TemporaryDirectory() as temp:
            data_dir = Path(temp)
            (data_dir / "world-clusters.json").write_text(
                '{\n  "clusters": [\n    {\n      "slug": "lahij",\n      "country": "Azerbaijan"\n    }\n  ]\n}\n',
                encoding="utf-8",
            )
            url = "https://ich.unesco.org/en/RL/copper-craftsmanship-of-lahij-00675"
            report = self.sample_report()
            report["results"] = [
                {"url": url, "status": 503, "availability": "http-error", "contentVerified": False},
            ]
            report["uniqueUrls"] = 1
            report["availabilityCounts"] = {"http-error": 1}
            affected = {
                url: [
                    {"dataset": "world-clusters.json", "record": "lahij", "field": "sources[0]"},
                ],
            }

            with patch.object(audit_sources, "DATA", data_dir):
                with patch.dict(audit_sources.os.environ, {"GITHUB_REPOSITORY": "", "GITHUB_SHA": ""}):
                    digest = audit_sources.build_digest(report, affected, [])

            self.assertEqual(
                [f"{item['dataset']}#{item['record']}" for item in digest["sourceRecords"]],
                ["world-clusters.json#lahij"],
            )
            entry = digest["sourceRecords"][0]
            self.assertIn("data/world-clusters.json#L", entry["link"])
            self.assertEqual(entry["issues"][0]["url"], url)
            rendered = audit_sources.render_digest(digest)
            self.assertIn("### world-clusters.json · lahij", rendered)
            self.assertIn("](../data/world-clusters.json#L", rendered)
            self.assertIn(url, rendered)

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
