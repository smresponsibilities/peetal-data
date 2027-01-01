"""Validate the public datasets and manifest without rewriting curated facts."""
import csv
import io
import json
import math
from datetime import date, datetime, timezone
from pathlib import Path
import re
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]*\.(json|csv)$")


# Stable v1 inputs consumed by Buypeetal. Additional datasets are allowed.
# Coordinate removals with the site before changing this contract.
REQUIRED_SITE_DATASETS = frozenset({
    "keyword-guides.json",
    "keywords-discovered.json",
    "mandi-rates.csv",
    "mandi-rates.json",
    "metal-benchmarks.json",
    "peetal-clusters.json",
    "sourcing-sources.json",
    "world-clusters.json",
})


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"{path.name}: invalid JSON ({error})") from error


def unique_ids(rows, field, label):
    values = [row.get(field) for row in rows]
    require(all(isinstance(value, str) and value.strip() for value in values), f"{label}: missing {field}")
    require(len(values) == len(set(values)), f"{label}: duplicate {field}")


def source_url(value, label):
    require(isinstance(value, str), f"{label}: missing source URL")
    parsed = urlsplit(value)
    require(parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password,
            f"{label}: source URL must be public HTTPS")


def checked_at(value, label):
    require(isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value),
            f"{label}: checkedAt must be an ISO date")
    try:
        checked_date = date.fromisoformat(value)
    except ValueError as error:
        raise ValueError(f"{label}: checkedAt must be an ISO date") from error
    require(checked_date <= datetime.now(timezone.utc).date(),
            f"{label}: checkedAt must not be in the future")


def validate_citation(source, label, require_registry_fields=False):
    require(isinstance(source, dict), f"{label}: source entry must be an object")
    source_url(source.get("url"), label)
    require(isinstance(source.get("title"), str) and source["title"].strip(),
            f"{label}: missing title")

    status = source.get("accessStatus")
    if require_registry_fields:
        for field in ("publisher", "supports", "limitations"):
            require(isinstance(source.get(field), str) and source[field].strip(),
                    f"{label}: missing {field}")
        status = source.get("accessStatus")
        require(status in ("content-reviewed", "partial", "not-reviewed"),
                f"{label}: invalid accessStatus")
        if status == "content-reviewed" or "checkedAt" in source:
            checked_at(source.get("checkedAt"), label)
    elif status is not None:
        require(status in ("content-reviewed", "partial", "not-reviewed"),
                f"{label}: invalid accessStatus")
        for field in ("supports", "limitations"):
            require(isinstance(source.get(field), str) and source[field].strip(),
                    f"{label}: {status} citation is missing {field}")
        if status == "content-reviewed" or "checkedAt" in source:
            checked_at(source.get("checkedAt"), label)
    elif "checkedAt" in source:
        checked_at(source.get("checkedAt"), label)


def validate_source_links(clusters, registry, dataset="peetal-clusters.json"):
    evidence = registry.get("sources") if isinstance(registry, dict) else None
    require(isinstance(evidence, list), "sourcing-sources.json: expected a sources array")
    by_id = {source.get("id"): source for source in evidence if isinstance(source, dict)}
    for cluster in clusters.get("clusters", []):
        for index, reference in enumerate(cluster.get("sources", [])):
            source_id = reference.get("sourceId")
            if source_id is None:
                continue
            label = f"{dataset}:{cluster.get('slug')}:{index}"
            require(isinstance(source_id, str) and source_id.strip(), f"{label}: sourceId must be non-empty text")
            canonical = by_id.get(source_id)
            require(canonical is not None, f"{label}: sourceId {source_id!r} is not in sourcing-sources.json")
            require(reference.get("url") == canonical.get("url"),
                    f"{label}: sourceId URL differs from sourcing-sources.json:{source_id}")



def validate_guide_discovery(rows):
    """Guard the records used to generate /guides/<slug>/ and its index."""
    label = "keyword-guides.json"
    require(isinstance(rows, list) and bool(rows), f"{label}: expected a non-empty array")
    require(all(isinstance(row, dict) for row in rows), f"{label}: guides must be objects")
    unique_ids(rows, "slug", label)
    slugs = {row["slug"] for row in rows}
    for row in rows:
        slug = row["slug"]
        require(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug),
                f"{label}: expected a lowercase, hyphenated URL segment, got {slug!r}")
        for field in ("title", "h1", "description"):
            require(isinstance(row.get(field), str) and row[field].strip(),
                    f"{label}:{slug}: missing {field}")
        links = row.get("sourcingLinks", [])
        require(isinstance(links, list), f"{label}:{slug}: sourcingLinks must be an array")
        for link in links:
            require(isinstance(link, dict) and isinstance(link.get("url"), str) and link["url"].strip(),
                    f"{label}:{slug}: sourcing link needs a URL")
            url = urlsplit(link["url"])
            # Check only direct links in the generated guides namespace. Source
            # websites and other Buypeetal route families have separate owners.
            if url.netloc or url.scheme or not url.path.startswith("/guides/") or url.path == "/guides/":
                continue
            target = url.path[len("/guides/"):].removesuffix("/")
            require(target in slugs, f"{label}:{slug}: no guide for sourcing link {link['url']!r}")


def validate_json(name, value):
    if name in ("peetal-clusters.json", "world-clusters.json"):
        require(isinstance(value, dict) and isinstance(value.get("clusters"), list), f"{name}: expected a clusters array")
        rows = value["clusters"]
        unique_ids(rows, "slug", name)
        for row in rows:
            require(isinstance(row.get("name"), str) and row["name"].strip(), f"{name}: record has no name")
            sources = row.get("sources", [])
            require(isinstance(sources, list), f"{name}: sources must be an array")
            for index, source in enumerate(sources):
                label = f"{name}:{row['slug']}:{index}"
                validate_citation(source, label)
        if name in ("peetal-clusters.json", "world-clusters.json"):
            validate_source_links(value, read_json(DATA / "sourcing-sources.json"), name)
    elif name == "sourcing-sources.json":
        require(isinstance(value, dict) and isinstance(value.get("sources"), list), f"{name}: expected a sources array")
        unique_ids(value["sources"], "id", name)
        unique_ids(value["sources"], "url", name)
        for source in value["sources"]:
            label = f"{name}:{source.get('id')}"
            validate_citation(source, label, require_registry_fields=True)
    elif name == "keyword-guides.json":
        validate_guide_discovery(value)
    elif name == "keywords-discovered.json":
        require(isinstance(value, dict) and isinstance(value.get("keywords"), list), f"{name}: expected a keywords array")
        require(all(isinstance(row, dict) and isinstance(row.get("keyword"), str) for row in value["keywords"]),
                f"{name}: every keyword record needs a keyword string")
    elif name == "mandi-rates.json":
        require(isinstance(value, dict) and set(value) == {"status", "currency", "notice", "benchmarks"},
                f"{name}: unexpected rate snapshot fields")
        require(value.get("status") == "unavailable" and value.get("currency") == "INR",
                f"{name}: rate snapshot must remain explicitly unavailable")
        require(isinstance(value.get("notice"), str) and value["notice"].strip(),
                f"{name}: missing withdrawal notice")
        require(value.get("benchmarks") == [], f"{name}: withdrawn snapshot cannot contain market values")
    elif name == "metal-benchmarks.json":
        validate_metal_benchmarks(value)


def validate_metal_benchmarks(value):
    label = "metal-benchmarks.json"
    require(isinstance(value, dict) and value.get("schemaVersion") == 1, f"{label}: unsupported schema")
    require(value.get("publisher") == "World Bank Group", f"{label}: unexpected publisher")
    require(value.get("dataset") == "Commodity Price Data (The Pink Sheet)", f"{label}: unexpected dataset")
    require(value.get("datasetPage") == "https://www.worldbank.org/en/research/commodity-markets",
            f"{label}: unexpected source page")
    source_url(value.get("datasetPage"), label)
    require(isinstance(value.get("provenance"), str) and value["provenance"].strip(),
            f"{label}: missing provenance")
    limitations = value.get("limitations")
    require(isinstance(limitations, list) and limitations and all(isinstance(item, str) and item.strip() for item in limitations),
            f"{label}: limitations must be non-empty text entries")
    require(isinstance(value.get("notice"), str) and "supplier quotations" in value["notice"].lower(),
            f"{label}: notice must distinguish benchmarks from supplier quotations")
    benchmarks = value.get("benchmarks")
    require(isinstance(benchmarks, list), f"{label}: benchmarks must be an array")

    if value.get("status") == "not_imported":
        require(value.get("publicationDate") is None and value.get("importedAt") is None and
                value.get("sourceWorkbookUrl") is None and not benchmarks,
                f"{label}: unimported snapshot cannot contain dates, a workbook URL or benchmark rows")
        return

    require(value.get("status") == "imported", f"{label}: unsupported snapshot status")
    try:
        publication_date = date.fromisoformat(value.get("publicationDate", ""))
        datetime.fromisoformat(value.get("importedAt", ""))
    except (TypeError, ValueError) as error:
        raise ValueError(f"{label}: publicationDate and importedAt must be ISO dates/timestamps") from error
    workbook_url = value.get("sourceWorkbookUrl")
    source_url(workbook_url, label)
    workbook_host = (urlsplit(workbook_url).hostname or "").lower()
    require(workbook_host == "worldbank.org" or workbook_host.endswith(".worldbank.org"),
            f"{label}: workbook URL must be hosted by the World Bank")
    require(isinstance(benchmarks, list) and len(benchmarks) == 3,
            f"{label}: imported snapshot must contain copper, tin and zinc")
    require(all(isinstance(row, dict) for row in benchmarks), f"{label}: benchmark rows must be objects")
    unique_ids(benchmarks, "metal", label)
    require({row["metal"] for row in benchmarks} == {"Copper", "Tin", "Zinc"},
            f"{label}: unexpected metal series")
    for row in benchmarks:
        require(isinstance(row.get("series"), str) and row["series"].strip(),
                f"{label}:{row['metal']}: missing source series")
        require(row.get("currency") == "USD" and row.get("unit") == "metric tonne" and
                row.get("quoteUnit") == "USD per metric tonne",
                f"{label}:{row['metal']}: currency or unit was not normalized")
        require(row.get("priceType") == "monthly_commodity_benchmark",
                f"{label}:{row['metal']}: unexpected price type")
        number = row.get("value")
        valid_number = isinstance(number, (int, float)) and not isinstance(number, bool)
        if valid_number:
            try:
                valid_number = math.isfinite(float(number)) and number > 0
            except (OverflowError, ValueError):
                valid_number = False
        require(valid_number, f"{label}:{row['metal']}: value must be a positive finite number")
        observation_month = row.get("observationMonth")
        require(isinstance(observation_month, str) and re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", observation_month),
                f"{label}:{row['metal']}: observationMonth must use YYYY-MM")
        try:
            observation_date = date.fromisoformat(f"{observation_month}-01")
        except ValueError as error:
            raise ValueError(f"{label}:{row['metal']}: invalid observation month") from error
        require(observation_date <= publication_date,
                f"{label}:{row['metal']}: observation month is after publication")


def validate_csv(path):
    lines = [line for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip() and not line.lstrip().startswith(("#", '"#'))]
    rows = list(csv.reader(io.StringIO("\n".join(lines))))
    require(rows and rows[0] and all(column.strip() for column in rows[0]), f"{path.name}: missing CSV header")
    require(len(rows[0]) == len(set(rows[0])), f"{path.name}: duplicate CSV columns")
    require(all(len(row) == len(rows[0]) for row in rows[1:]), f"{path.name}: row width differs from header")


def validate_manifest(manifest):
    version = manifest.get("schemaVersion") if isinstance(manifest, dict) else None
    require(not isinstance(version, bool) and version == 1, "manifest.json: unsupported schemaVersion")
    files = manifest.get("files")
    require(isinstance(files, list) and files, "manifest.json: files must be a non-empty array")

    declared = {}
    for item in files:
        require(isinstance(item, dict), "manifest.json: file entries must be objects")
        name = item.get("name")
        fmt = item.get("format")
        require(isinstance(name, str) and NAME_PATTERN.fullmatch(name), f"manifest.json: unsafe filename {name!r}")
        require(fmt in ("json", "csv") and name.endswith(f".{fmt}"), f"manifest.json: invalid format for {name}")
        require(name not in declared, f"manifest.json: duplicate file {name}")
        declared[name] = fmt

    missing = sorted(REQUIRED_SITE_DATASETS.difference(declared))
    require(not missing, f"manifest.json: missing datasets required by Buypeetal: {', '.join(missing)}")
    return declared


def main():
    declared = validate_manifest(read_json(DATA / "manifest.json"))
    actual = {path.name for path in DATA.iterdir() if path.is_file() and path.suffix in (".json", ".csv") and path.name != "manifest.json"}
    require(actual == set(declared), f"manifest.json: dataset list mismatch (unlisted={sorted(actual - set(declared))}, missing={sorted(set(declared) - actual)})")

    summaries = []
    for name, fmt in sorted(declared.items()):
        path = DATA / name
        require(path.is_file(), f"missing dataset: {name}")
        if fmt == "json":
            value = read_json(path)
            validate_json(name, value)
            summaries.append(f"{name}: JSON valid")
        else:
            validate_csv(path)
            summaries.append(f"{name}: CSV valid")

    print(f"Validated {len(declared)} datasets from peetal-data/data/manifest.json")
    for summary in summaries:
        print(f"- {summary}")


if __name__ == "__main__":
    main()
