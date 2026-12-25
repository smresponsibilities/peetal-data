import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import audit_sources
import validate_data


class SourceLinkTests(unittest.TestCase):
    def test_accepts_matching_registry_link(self):
        clusters = {"clusters": [{"slug": "swamimalai", "sources": [
            {"sourceId": "india-test", "url": "https://example.gov.in/craft"}
        ]}]}
        registry = {"sources": [{"id": "india-test", "url": "https://example.gov.in/craft"}]}

        validate_data.validate_source_links(clusters, registry)

    def test_rejects_unknown_source_id(self):
        clusters = {"clusters": [{"slug": "swamimalai", "sources": [
            {"sourceId": "missing", "url": "https://example.gov.in/craft"}
        ]}]}

        with self.assertRaisesRegex(ValueError, "is not in sourcing-sources.json"):
            validate_data.validate_source_links(clusters, {"sources": []})

    def test_rejects_registry_url_mismatch(self):
        clusters = {"clusters": [{"slug": "swamimalai", "sources": [
            {"sourceId": "india-test", "url": "https://example.gov.in/other"}
        ]}]}
        registry = {"sources": [{"id": "india-test", "url": "https://example.gov.in/craft"}]}

        with self.assertRaisesRegex(ValueError, "sourceId URL differs"):
            validate_data.validate_source_links(clusters, registry)

    def test_data_citation_ids_match_canonical_registry(self):
        registry = validate_data.read_json(ROOT / "data/sourcing-sources.json")
        for filename in ("peetal-clusters.json", "world-clusters.json"):
            clusters = validate_data.read_json(ROOT / "data" / filename)

            validate_data.validate_source_links(clusters, registry, filename)

    def test_world_cluster_citation_links_are_checked(self):
        clusters = {"clusters": [{"slug": "pembarthi", "sources": [
            {"sourceId": "india-gi-194", "url": "https://example.gov.in/other"}
        ]}]}
        registry = {"sources": [{"id": "india-gi-194", "url": "https://example.gov.in/craft"}]}

        with self.assertRaisesRegex(ValueError, "sourceId URL differs"):
            validate_data.validate_source_links(clusters, registry, "world-clusters.json")

    def test_curated_indian_references_are_in_daily_audit_input(self):
        required = {
            "https://www.tamilnadutourism.tn.gov.in/experiences/bronze-idols-statues",
            "https://www.tamilnadutourism.tn.gov.in/photos/crafts",
            "https://www.tamilnadutourism.tn.gov.in/photos/art-and-culture",
            "https://www.dcmsme.gov.in/schemes/innovationclusters4.5.2011.pdf",
            "https://search.ipindia.gov.in/GIRPublicSearch/Application/Details/194",
            "https://www.dsource.in/print/gallery/thathera-jaipur",
            "https://www.keralatourism.org/destination/kunhimangalam-heritage-village-kannur-unique/706/",
            "https://www.uttarakhandtourism.gov.in/package-details/A%20WALK%20THROUGH%20THE%20BAZAARS%20OF%20ALMORA",
            "https://assam.gov.in/about-us/391",
            "https://www.dcmsme.gov.in/schemes/Supplymentary%2055th.pdf",
        }

        self.assertTrue(required.issubset(set(audit_sources.source_urls())))

    def test_every_stored_citation_url_is_in_daily_audit_input(self):
        checked = set(audit_sources.source_urls())
        stored = set()
        for filename in ("peetal-clusters.json", "world-clusters.json"):
            dataset = validate_data.read_json(ROOT / "data" / filename)
            for row in dataset["clusters"]:
                for source in row.get("sources", []):
                    stored.add(source["url"])
        registry = validate_data.read_json(ROOT / "data/sourcing-sources.json")
        for source in registry["sources"]:
            stored.add(source["url"])

        self.assertTrue(stored)
        self.assertEqual(stored, checked)

    def test_source_registry_rows_are_in_daily_audit_input(self):
        registry = validate_data.read_json(ROOT / "data/sourcing-sources.json")
        required = {source["url"] for source in registry["sources"]}
        self.assertTrue(required, "sourcing-sources.json must contain registry rows")
        self.assertTrue(required.issubset(set(audit_sources.source_urls())))

    def test_international_citation_urls_are_in_daily_audit_input(self):
        dataset = validate_data.read_json(ROOT / "data/world-clusters.json")
        international = {
            source["url"]
            for row in dataset["clusters"]
            if row.get("country") != "India"
            for source in row.get("sources", [])
        }

        self.assertTrue(international, "world-clusters.json must contain international citation URLs")
        self.assertTrue(international.issubset(set(audit_sources.source_urls())))

        required = {
            "https://ich.unesco.org/en/RL/copper-craftsmanship-of-lahij-00675",
            "https://whc.unesco.org/en/list/170",
            "https://ci.turkpatent.gov.tr/cografi-isaretler/38030",
            "https://www.youtube.com/watch?v=s4IpqnBW0x0",
        }
        self.assertTrue(required.issubset(international))

    def test_rejects_future_or_non_iso_source_review_dates(self):
        source = {
            "id": "test-source",
            "title": "Test source",
            "publisher": "Test publisher",
            "url": "https://example.gov/source",
            "accessStatus": "content-reviewed",
            "supports": "A limited, explicit claim.",
            "limitations": "No supplier or product verification.",
            "checkedAt": (date.today() + timedelta(days=1)).isoformat(),
        }
        with self.assertRaisesRegex(ValueError, "must not be in the future"):
            validate_data.validate_json("sourcing-sources.json", {"sources": [source]})

        source["checkedAt"] = "2026-2-3"
        with self.assertRaisesRegex(ValueError, "must be an ISO date"):
            validate_data.validate_json("sourcing-sources.json", {"sources": [source]})

    def test_reviewed_cluster_citations_require_context_limitations_and_check_date(self):
        citation = {
            "url": "https://example.gov/source",
            "title": "Example authority: reviewed page",
            "accessStatus": "content-reviewed",
            "supports": "A limited, explicit claim.",
            "limitations": "No supplier or product verification.",
        }
        clusters = {"clusters": [{"slug": "example", "name": "Example", "sources": [citation]}]}
        with self.assertRaisesRegex(ValueError, "checkedAt must be an ISO date"):
            validate_data.validate_json("world-clusters.json", clusters)

        citation["checkedAt"] = date.today().isoformat()
        validate_data.validate_json("world-clusters.json", clusters)

    def test_unreviewed_citations_remain_explicitly_limited_without_invented_dates(self):
        citation = {
            "url": "https://example.gov/source",
            "title": "Example authority: unreviewed page",
            "accessStatus": "not-reviewed",
            "supports": "This source was not re-read in the current audit.",
            "limitations": "Do not rely on it for supplier or product verification.",
        }
        validate_data.validate_json("world-clusters.json", {
            "clusters": [{"slug": "example", "name": "Example", "sources": [citation]}]
        })
        validate_data.validate_json("sourcing-sources.json", {
            "sources": [{
                "id": "example-source",
                "title": citation["title"],
                "publisher": "Example authority",
                "url": citation["url"],
                "accessStatus": citation["accessStatus"],
                "supports": citation["supports"],
                "limitations": citation["limitations"],
            }]
        })


class WithdrawnRateSnapshotTests(unittest.TestCase):
    def test_rate_snapshot_is_explicitly_unavailable_and_contains_no_market_values(self):
        snapshot = validate_data.read_json(ROOT / "data/mandi-rates.json")
        validate_data.validate_json("mandi-rates.json", snapshot)
        self.assertEqual(snapshot["status"], "unavailable")
        self.assertEqual(snapshot["benchmarks"], [])
        self.assertNotIn("last_updated", snapshot)
        self.assertNotIn("next_revision", snapshot)

        with self.assertRaisesRegex(ValueError, "cannot contain market values"):
            validate_data.validate_json("mandi-rates.json", {**snapshot, "benchmarks": [{"rate": 100}]})


if __name__ == "__main__":
    unittest.main()
