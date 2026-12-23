import sys
import unittest
from datetime import date
from io import BytesIO
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import import_world_bank_metals as importer


MONTHLY_SHEET = """<?xml version="1.0" encoding="UTF-8"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <sheetData>
    <row r="1"><c r="A1" t="inlineStr"><is><t>World Bank Commodity Price Data</t></is></c></row>
    <row r="2"><c r="A2" t="inlineStr"><is><t>Monthly prices in nominal US dollars, 1960 to present</t></is></c></row>
    <row r="3"><c r="A3" t="inlineStr"><is><t>Updated as of: November 2, 2026</t></is></c></row>
    <row r="4">
      <c r="A4" t="inlineStr"><is><t>Date</t></is></c>
      <c r="B4" t="inlineStr"><is><t>Copper (LME) ($/mt)</t></is></c>
      <c r="C4" t="inlineStr"><is><t>Tin (LME) ($/mt)</t></is></c>
      <c r="D4" t="inlineStr"><is><t>Zinc (LME) ($/mt)</t></is></c>
    </row>
    {observation_rows}
  </sheetData>
</worksheet>"""

DESCRIPTION_SHEET = """<?xml version="1.0" encoding="UTF-8"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>Monthly prices in nominal US dollars. Updated as of: {publication}</t></is></c></row></sheetData>
</worksheet>"""

WORKBOOK_XML = """<?xml version="1.0" encoding="UTF-8"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
 xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
 <sheets>
  <sheet name="Monthly Prices" sheetId="1" r:id="rId1"/>
  <sheet name="Description" sheetId="2" r:id="rId2"/>
 </sheets>
</workbook>"""

RELATIONSHIPS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
 <Relationship Id="rId1" Type="worksheet" Target="worksheets/sheet1.xml"/>
 <Relationship Id="rId2" Type="worksheet" Target="worksheets/sheet2.xml"/>
</Relationships>"""


def row_xml(row_number, month, values):
    cells = [f'<c r="A{row_number}" t="inlineStr"><is><t>{month}</t></is></c>']
    for column, value in zip("BCD", values):
        cells.append(f'<c r="{column}{row_number}"><v>{value}</v></c>')
    return f'<row r="{row_number}">{"".join(cells)}</row>'


def make_workbook(months=None, publication="November 2, 2026", include_tin=True):
    months = months or [
        ("2026M09", ("9500", "29000", "3100")),
        ("2026M10", ("9800", "30000", "3200")),
    ]
    observation_rows = "".join(row_xml(index + 5, month, values)
                                for index, (month, values) in enumerate(months))
    monthly = MONTHLY_SHEET.format(observation_rows=observation_rows)
    if not include_tin:
        monthly = monthly.replace(
            '<c r="C4" t="inlineStr"><is><t>Tin (LME) ($/mt)</t></is></c>', "")
    description = DESCRIPTION_SHEET.format(publication=publication)
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("xl/workbook.xml", WORKBOOK_XML)
        archive.writestr("xl/_rels/workbook.xml.rels", RELATIONSHIPS_XML)
        archive.writestr("xl/worksheets/sheet1.xml", monthly)
        archive.writestr("xl/worksheets/sheet2.xml", description)
    return buffer.getvalue()


class WorldBankMetalImporterTests(unittest.TestCase):
    workbook_url = "https://thedocs.worldbank.org/en/doc/example/related/CMO-Historical-Data-Monthly.xlsx"
    today = date(2026, 11, 22)

    def test_imports_latest_observations_with_explicit_dates_and_units(self):
        snapshot = importer.parse_workbook(make_workbook(), self.workbook_url, today=self.today,
                                           imported_at="2026-11-22T00:00:00+00:00")

        self.assertEqual(snapshot["publicationDate"], "2026-11-02")
        self.assertEqual(snapshot["importedAt"], "2026-11-22T00:00:00+00:00")
        self.assertEqual([row["metal"] for row in snapshot["benchmarks"]], ["Copper", "Tin", "Zinc"])
        self.assertEqual([row["observationMonth"] for row in snapshot["benchmarks"]], ["2026-10"] * 3)
        self.assertTrue(all(row["currency"] == "USD" for row in snapshot["benchmarks"]))
        self.assertTrue(all(row["unit"] == "metric tonne" for row in snapshot["benchmarks"]))
        self.assertTrue(all(row["priceType"] == "monthly_commodity_benchmark" for row in snapshot["benchmarks"]))
        self.assertIn("not supplier quotations", snapshot["notice"])

    def test_rejects_future_publication_dates(self):
        workbook = make_workbook(publication="December 2, 2026")
        with self.assertRaisesRegex(ValueError, "publication date is in the future"):
            importer.parse_workbook(workbook, self.workbook_url, today=self.today)

    def test_rejects_stale_publication_dates(self):
        workbook = make_workbook(publication="August 15, 2026")
        with self.assertRaisesRegex(ValueError, "publication is stale"):
            importer.parse_workbook(workbook, self.workbook_url, today=self.today)

    def test_rejects_stale_observation_months(self):
        workbook = make_workbook(months=[("2026M08", ("9500", "29000", "3100"))])
        with self.assertRaisesRegex(ValueError, "observation is stale"):
            importer.parse_workbook(workbook, self.workbook_url, today=self.today)

    def test_rejects_observations_after_publication_month(self):
        workbook = make_workbook(months=[("2026M12", ("9500", "29000", "3100"))])
        with self.assertRaisesRegex(ValueError, "observation month 2026-12 is in the future"):
            importer.parse_workbook(workbook, self.workbook_url, today=self.today)

    def test_rejects_malformed_values_and_missing_series(self):
        malformed = make_workbook(months=[("2026M10", ("9500", "not-a-price", "3100"))])
        with self.assertRaisesRegex(ValueError, "Malformed Tin value"):
            importer.parse_workbook(malformed, self.workbook_url, today=self.today)

        missing_series = make_workbook(include_tin=False)
        with self.assertRaisesRegex(ValueError, "exactly one Tin monthly-price column"):
            importer.parse_workbook(missing_series, self.workbook_url, today=self.today)

        overflow = make_workbook(months=[("2026M10", ("1e9999", "29000", "3100"))])
        with self.assertRaisesRegex(ValueError, "Invalid Copper value"):
            importer.parse_workbook(overflow, self.workbook_url, today=self.today)

    def test_rejects_non_workbook_payloads_and_non_world_bank_urls(self):
        with self.assertRaisesRegex(ValueError, "not a valid XLSX"):
            importer.parse_workbook(b"not a workbook", self.workbook_url, today=self.today)
        with self.assertRaisesRegex(ValueError, "World Bank hosts"):
            importer.parse_workbook(make_workbook(), "https://example.com/metals.xlsx", today=self.today)

    def test_discovers_only_the_official_monthly_workbook_link(self):
        html = '<a href="/doc/123/related/CMO-Historical-Data-Monthly.xlsx">Monthly prices</a>'
        self.assertEqual(
            importer.discover_workbook_url(html),
            "https://www.worldbank.org/doc/123/related/CMO-Historical-Data-Monthly.xlsx",
        )
        with self.assertRaisesRegex(ValueError, "exactly one"):
            importer.discover_workbook_url("<html>No workbook link</html>")


if __name__ == "__main__":
    unittest.main()
