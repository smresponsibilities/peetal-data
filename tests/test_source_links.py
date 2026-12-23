import sys
import unittest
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
        clusters = validate_data.read_json(ROOT / "data/peetal-clusters.json")
        registry = validate_data.read_json(ROOT / "data/sourcing-sources.json")

        validate_data.validate_source_links(clusters, registry)

    def test_curated_indian_references_are_in_daily_audit_input(self):
        required = {
            "https://www.tamilnadutourism.tn.gov.in/experiences/bronze-idols-statues",
            "https://www.tamilnadutourism.tn.gov.in/photos/crafts",
            "https://www.tamilnadutourism.tn.gov.in/photos/art-and-culture",
            "https://www.dcmsme.gov.in/schemes/innovationclusters4.5.2011.pdf",
        }

        self.assertTrue(required.issubset(set(audit_sources.source_urls())))


if __name__ == "__main__":
    unittest.main()
