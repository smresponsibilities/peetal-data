"""Producer-side checks for the site's manifest v1 contract."""
import unittest

from scripts.validate_data import DATA, read_json, validate_manifest


class SiteManifestTests(unittest.TestCase):
    def setUp(self):
        self.manifest = read_json(DATA / "manifest.json")

    def test_removing_required_datasets_together_lists_all_missing(self):
        missing = {"mandi-rates.csv", "metal-benchmarks.json"}
        self.manifest["files"] = [row for row in self.manifest["files"] if row["name"] not in missing]
        with self.assertRaisesRegex(ValueError, r"missing datasets required by Buypeetal: mandi-rates\.csv, metal-benchmarks\.json"):
            validate_manifest(self.manifest)

    def test_additional_datasets_remain_supported(self):
        self.manifest["files"].append({"name": "new-reference.json", "format": "json"})
        self.assertEqual(validate_manifest(self.manifest)["new-reference.json"], "json")

    def test_boolean_is_not_schema_version_one(self):
        self.manifest["schemaVersion"] = True
        with self.assertRaisesRegex(ValueError, "unsupported schemaVersion"):
            validate_manifest(self.manifest)

    def test_equivalent_json_number_is_version_one(self):
        self.manifest["schemaVersion"] = 1.0
        self.assertIn("metal-benchmarks.json", validate_manifest(self.manifest))
