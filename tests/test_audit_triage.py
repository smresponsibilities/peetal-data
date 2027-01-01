import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_sources as audit


class SourceTriageTests(unittest.TestCase):
    def test_bot_form_is_not_reviewable_even_on_200(self):
        self.assertEqual(
            audit.availability_for(200, "This question is for testing whether you are a human visitor."),
            "challenge-or-restricted",
        )

    def test_digest_separates_transport_from_http_and_keeps_partial_even_on_success(self):
        cases = [
            ("fin", 200, "responded", "partial"),
            ("can", None, "unavailable-or-blocked", "partial"),
            ("yog", 503, "http-error", "content-reviewed"),
            ("oax", 500, "http-error", None),
            ("old", 404, "http-error", None),
            ("bot", 503, "challenge-or-restricted", None),
        ]
        urls = {key: f"https://example.org/{key}" for key, *_ in cases}
        checks = [{"url": urls[k], "status": code, "availability": avail, "contentVerified": False}
                  for k, code, avail, _ in cases]
        affected = {urls[k]: [{"dataset": "sourcing-sources.json", "record": k, "field": "sources",
                               "accessStatus": status}] for k, _, _, status in cases}
        report = {"checkedAt": "2027-01-01T00:00:00Z", "uniqueUrls": len(checks),
                  "availabilityCounts": {}, "results": checks, "notice": "No source edits."}
        with patch.object(audit, "record_link", return_value="../data/sourcing-sources.json"):
            digest = audit.build_digest(report, affected, [])
        self.assertEqual([f["status"] for f in digest["httpErrors"]], [503, 500, 404])
        self.assertEqual([f["url"] for f in digest["transportFailures"]], [urls["can"]])
        self.assertEqual([f["url"] for f in digest["challengePages"]], [urls["bot"]])
        self.assertEqual([f["record"] for f in digest["partialRegistry"]], ["can", "fin"])
        self.assertFalse(digest["factsChanged"])
        rendered = audit.render_digest(digest)
        self.assertEqual(rendered.count("server error, recheck before replacing"), 2)
        self.assertIn("can · unavailable-or-blocked (no HTTP status)", rendered)
        self.assertIn("fin · responded (HTTP 200)", rendered)


if __name__ == "__main__":
    unittest.main()
