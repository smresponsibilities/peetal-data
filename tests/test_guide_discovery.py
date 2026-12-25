import unittest

from scripts.validate_data import validate_json


def guide(slug="buying-guide", **fields):
    return {"slug": slug, "title": "Buying guide", "h1": "Choosing a vessel",
            "description": "What to check.", **fields}


class GuideDiscoveryTests(unittest.TestCase):
    def validate(self, rows):
        validate_json("keyword-guides.json", rows)

    def test_forward_link_and_other_route_owners(self):
        self.validate([guide(sourcingLinks=[{"url": path} for path in (
            "/guides/another-guide/#sources", "/guides/", "/clusters/sources/",
            "https://example.org/guides/not-owned/")]), guide("another-guide")])

    def test_stale_link_is_attributed_to_its_guide(self):
        with self.assertRaisesRegex(ValueError, "buying-guide: no guide.*retired"):
            self.validate([guide(sourcingLinks=[{"url": "/guides/retired/"}])])

    def test_reject_missing_metadata_and_noncanonical_route(self):
        for field in ("title", "description", "h1"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "missing " + field):
                self.validate([guide(**{field: " "})])
        for slug in ("Two Words", "two/words", "two--words", "guide#fragment"):
            with self.subTest(slug=slug), self.assertRaisesRegex(ValueError, "URL segment"):
                self.validate([guide(slug)])

    def test_empty_guide_export_is_not_publishable(self):
        with self.assertRaisesRegex(ValueError, "non-empty"):
            self.validate([])
