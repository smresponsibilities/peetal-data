"""Import dated metal benchmarks from the World Bank Pink Sheet workbook."""
import argparse
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from io import BytesIO
import json
import math
from pathlib import Path
import posixpath
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUTPUT = DATA / "metal-benchmarks.json"
SOURCE_PAGE_URL = "https://www.worldbank.org/en/research/commodity-markets"
USER_AGENT = "Peetal-data World Bank Pink Sheet importer/1.0"
MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 80 * 1024 * 1024
MAX_PUBLICATION_AGE_DAYS = 62
MAX_OBSERVATION_AGE_MONTHS = 2

MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
DOC_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
NS = {"main": MAIN_NS, "rel": DOC_REL_NS, "pkg": PKG_REL_NS}
MONTH_RE = re.compile(r"^(\d{4})M(\d{1,2})$", re.IGNORECASE)
UPDATED_RE = re.compile(r"updated\s+as\s+of\s*:?\s*([A-Za-z]+\s+\d{1,2},?\s+\d{4})", re.IGNORECASE)
UNIT_RE = re.compile(r"(?:US\s*)?\$\s*/\s*(?:mt|metric\s*ton(?:ne)?s?)\b", re.IGNORECASE)
SERIES = {
    "copper": ("Copper", re.compile(r"\bcopper\b", re.IGNORECASE)),
    "tin": ("Tin", re.compile(r"\btin\b", re.IGNORECASE)),
    "zinc": ("Zinc", re.compile(r"\bzinc\b", re.IGNORECASE)),
}
MISSING_VALUES = {"", "...", "..", ".", "-", "—", "n.a.", "na", "n/a"}


class WorldBankLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.workbook_urls = set()

    def handle_starttag(self, tag, attrs):
        if tag.lower() != "a":
            return
        href = dict(attrs).get("href")
        if not href:
            return
        absolute = urllib.parse.urljoin(SOURCE_PAGE_URL, href)
        if posixpath.basename(urllib.parse.urlsplit(absolute).path).lower() == "cmo-historical-data-monthly.xlsx":
            self.workbook_urls.add(absolute)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def official_url(url):
    parsed = urllib.parse.urlsplit(url)
    host = (parsed.hostname or "").lower()
    require(parsed.scheme == "https" and (host == "worldbank.org" or host.endswith(".worldbank.org")),
            "World Bank requests and redirects must remain on HTTPS World Bank hosts")
    require(not parsed.username and not parsed.password and parsed.port in (None, 443),
            "World Bank URL contains unsupported authority details")
    return url


class WorldBankRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return super().redirect_request(request, response, code, message, headers, official_url(new_url))


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    opener = urllib.request.build_opener(WorldBankRedirect())
    with opener.open(request, timeout=30) as response:
        require(response.status == 200, f"World Bank returned HTTP {response.status}")
        payload = response.read(MAX_DOWNLOAD_BYTES + 1)
    require(len(payload) <= MAX_DOWNLOAD_BYTES, "World Bank response exceeds the 20 MiB import limit")
    return payload


def discover_workbook_url(page_html):
    links = WorldBankLinks()
    links.feed(page_html)
    require(len(links.workbook_urls) == 1,
            "World Bank page did not expose exactly one monthly historical workbook")
    url = next(iter(links.workbook_urls))
    official_url(url)
    return url


def column_index(reference):
    match = re.match(r"([A-Z]+)", reference.upper())
    require(match is not None, f"Invalid spreadsheet cell reference: {reference!r}")
    result = 0
    for character in match.group(1):
        result = result * 26 + ord(character) - ord("A") + 1
    return result - 1


def read_zip_xml(archive, name):
    try:
        return ET.fromstring(archive.read(name))
    except KeyError as error:
        raise ValueError(f"Workbook is missing {name}") from error
    except ET.ParseError as error:
        raise ValueError(f"Workbook has malformed XML in {name}") from error


def shared_strings(archive):
    try:
        root = read_zip_xml(archive, "xl/sharedStrings.xml")
    except ValueError as error:
        if "missing xl/sharedStrings.xml" in str(error):
            return []
        raise
    return ["".join(node.text or "" for node in item.findall(".//main:t", NS))
            for item in root.findall("main:si", NS)]


def workbook_sheets(archive):
    workbook = read_zip_xml(archive, "xl/workbook.xml")
    relationships = read_zip_xml(archive, "xl/_rels/workbook.xml.rels")
    targets = {item.get("Id"): item.get("Target")
               for item in relationships.findall("pkg:Relationship", NS)}
    sheets = {}
    for sheet in workbook.findall("main:sheets/main:sheet", NS):
        relationship_id = sheet.get(f"{{{DOC_REL_NS}}}id")
        target = targets.get(relationship_id)
        require(target, f"Workbook sheet {sheet.get('name')!r} has no relationship")
        path = posixpath.normpath(target.lstrip("/") if target.startswith("/") else posixpath.join("xl", target))
        sheets[sheet.get("name")] = path
    return sheets


def cell_value(cell, strings):
    cell_type = cell.get("t")
    if cell_type == "inlineStr":
        return "".join(node.text or "" for node in cell.findall(".//main:t", NS))
    value = cell.find("main:v", NS)
    if value is None or value.text is None:
        return ""
    if cell_type == "s":
        try:
            return strings[int(value.text)]
        except (ValueError, IndexError) as error:
            raise ValueError("Workbook contains an invalid shared-string reference") from error
    return value.text


def worksheet_rows(archive, path, strings):
    root = read_zip_xml(archive, path)
    rows = []
    for row in root.findall(".//main:sheetData/main:row", NS):
        row_number = int(row.get("r", len(rows) + 1))
        values = {}
        for cell in row.findall("main:c", NS):
            reference = cell.get("r")
            require(reference, "Workbook contains a cell without a coordinate")
            values[column_index(reference)] = cell_value(cell, strings)
        rows.append((row_number, values))
    return rows


def get_sheet(archive, sheets, name, strings):
    path = sheets.get(name)
    require(path is not None, f"Workbook is missing the {name!r} worksheet")
    return worksheet_rows(archive, path, strings)


def parse_publication_date(description_rows):
    text = " ".join(str(value) for _, row in description_rows for value in row.values())
    match = UPDATED_RE.search(text)
    require(match is not None, "Description worksheet is missing an 'Updated as of' publication date")
    date_text = re.sub(r"\s+", " ", match.group(1)).strip().rstrip(",")
    for pattern in ("%B %d, %Y", "%B %d %Y"):
        try:
            return datetime.strptime(date_text, pattern).date()
        except ValueError:
            continue
    raise ValueError(f"Unrecognized Pink Sheet publication date: {date_text!r}")


def month_from_cell(value):
    match = MONTH_RE.fullmatch(str(value).strip())
    if not match:
        return None
    year, month = map(int, match.groups())
    require(1 <= month <= 12, f"Invalid observation month: {value!r}")
    return date(year, month, 1)


def find_data_rows(price_rows):
    for index, (row_number, values) in enumerate(price_rows):
        if month_from_cell(values.get(0, "")):
            return index
    raise ValueError("Monthly Prices worksheet has no YYYY Mmm observation rows")


def read_prices(price_rows, publication_date, today):
    first_data_index = find_data_rows(price_rows)
    header_rows = price_rows[:first_data_index]
    data_rows = price_rows[first_data_index:]
    require(any(re.search(r"nominal\s+US\s+dollars", str(value), re.IGNORECASE)
                for _, row in header_rows for value in row.values()),
            "Workbook does not identify monthly prices as nominal US dollars")

    columns = {}
    maximum_column = max((column for _, row in header_rows for column in row), default=0)
    for key, (label, pattern) in SERIES.items():
        matches = []
        for column in range(1, maximum_column + 1):
            header = " ".join(str(row[column]) for _, row in header_rows if column in row)
            if pattern.search(header) and UNIT_RE.search(header):
                matches.append((column, header))
        require(len(matches) == 1,
                f"Expected exactly one {label} monthly-price column in USD per metric tonne; found {len(matches)}")
        columns[key] = matches[0]

    result = []
    observed_months = []
    for _, row in data_rows:
        raw_month = str(row.get(0, "")).strip()
        if not raw_month:
            continue
        observation_month = month_from_cell(raw_month)
        require(observation_month is not None, f"Malformed observation month: {raw_month!r}")
        observed_months.append(observation_month)
    require(len(observed_months) == len(set(observed_months)), "Monthly Prices worksheet contains duplicate observation months")
    current_month = date(today.year, today.month, 1)
    publication_month = date(publication_date.year, publication_date.month, 1)
    require(publication_date <= today, "Pink Sheet publication date is in the future")
    age_days = (today - publication_date).days
    require(age_days <= MAX_PUBLICATION_AGE_DAYS,
            f"Pink Sheet publication is stale ({age_days} days old; maximum is {MAX_PUBLICATION_AGE_DAYS})")

    for key, (label, _) in SERIES.items():
        column, header = columns[key]
        observations = []
        for _, row in data_rows:
            observation_date = month_from_cell(row.get(0, ""))
            if observation_date is None:
                continue
            raw = str(row.get(column, "")).strip()
            if raw.lower() in MISSING_VALUES:
                continue
            try:
                value = Decimal(raw.replace(",", ""))
            except InvalidOperation as error:
                raise ValueError(f"Malformed {label} value for {observation_date:%Y-%m}: {raw!r}") from error
            require(value.is_finite() and value > 0,
                    f"Invalid {label} value for {observation_date:%Y-%m}: {raw!r}")
            try:
                number = float(value)
            except (OverflowError, ValueError) as error:
                raise ValueError(f"Invalid {label} value for {observation_date:%Y-%m}: {raw!r}") from error
            require(math.isfinite(number) and number > 0,
                    f"Invalid {label} value for {observation_date:%Y-%m}: {raw!r}")
            observations.append((observation_date, number))
        require(observations, f"Monthly Prices worksheet has no usable {label} observations")
        observation_date, value = max(observations, key=lambda item: item[0])
        observation_month = date(observation_date.year, observation_date.month, 1)
        require(observation_month <= current_month,
                f"{label} observation month {observation_month:%Y-%m} is in the future")
        require(observation_month <= publication_month,
                f"{label} observation month is later than the publication month")
        age_months = (today.year - observation_date.year) * 12 + today.month - observation_date.month
        require(age_months <= MAX_OBSERVATION_AGE_MONTHS,
                f"{label} observation is stale ({age_months} months old; maximum is {MAX_OBSERVATION_AGE_MONTHS})")
        result.append({
            "metal": label,
            "series": header,
            "observationMonth": observation_date.strftime("%Y-%m"),
            "value": value,
            "currency": "USD",
            "unit": "metric tonne",
            "quoteUnit": "USD per metric tonne",
            "priceType": "monthly_commodity_benchmark",
        })
    return result


def parse_workbook(payload, workbook_url, today=None, imported_at=None):
    today = today or date.today()
    workbook_url = official_url(workbook_url)
    try:
        archive = zipfile.ZipFile(BytesIO(payload))
    except (zipfile.BadZipFile, OSError) as error:
        raise ValueError("World Bank response is not a valid XLSX workbook") from error
    with archive:
        total_size = sum(item.file_size for item in archive.infolist())
        require(total_size <= MAX_UNCOMPRESSED_BYTES, "Workbook expands beyond the 80 MiB safety limit")
        strings = shared_strings(archive)
        sheets = workbook_sheets(archive)
        publication_date = parse_publication_date(get_sheet(archive, sheets, "Description", strings))
        benchmarks = read_prices(get_sheet(archive, sheets, "Monthly Prices", strings), publication_date, today)

    return {
        "schemaVersion": 1,
        "status": "imported",
        "publisher": "World Bank Group",
        "dataset": "Commodity Price Data (The Pink Sheet)",
        "datasetPage": SOURCE_PAGE_URL,
        "sourceWorkbookUrl": workbook_url,
        "publicationDate": publication_date.isoformat(),
        "importedAt": imported_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "benchmarks": benchmarks,
        "provenance": "Values are the latest available monthly observations extracted from the World Bank Pink Sheet Monthly Prices worksheet. The publication date is taken from the workbook Description worksheet; each observation month is kept separately.",
        "limitations": [
            "These are monthly commodity-market benchmarks, not live or intraday exchange quotations.",
            "They are not supplier quotations, local landed prices, scrap prices, alloy prices, or finished-product prices.",
            "Series specifications and benchmark markets can differ by metal; this import does not establish material quality, purity, availability, or a transaction price.",
            "The workbook is revised periodically. Re-import only after the source passes publication-date and observation-freshness checks.",
            "Check World Bank terms of use before redistributing data in commercial products.",
        ],
        "notice": "These exchange-related commodity benchmarks are not supplier quotations. Do not present them as such.",
    }


def download_latest_workbook():
    page = fetch(SOURCE_PAGE_URL).decode("utf-8", errors="replace")
    workbook_url = discover_workbook_url(page)
    return workbook_url, fetch(workbook_url)


def write_snapshot(output, snapshot):
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + ".tmp")
    temporary.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT, help="snapshot path (default: data/metal-benchmarks.json)")
    args = parser.parse_args()
    try:
        workbook_url, payload = download_latest_workbook()
        snapshot = parse_workbook(payload, workbook_url)
        write_snapshot(args.output, snapshot)
    except (OSError, ValueError, urllib.error.URLError, TimeoutError, zipfile.BadZipFile) as error:
        parser.exit(1, f"Import rejected; no snapshot was written: {error}\n")
    print(f"Imported {len(snapshot['benchmarks'])} dated metal benchmarks; publication date {snapshot['publicationDate']}.")


if __name__ == "__main__":
    main()
