"""Validate the public datasets and manifest without rewriting curated facts."""
import csv
import io
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]*\.(json|csv)$")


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
                require(isinstance(source, dict), f"{name}: source entry must be an object")
                source_url(source.get("url"), f"{name}:{row['slug']}:{index}")
    elif name == "sourcing-sources.json":
        require(isinstance(value, dict) and isinstance(value.get("sources"), list), f"{name}: expected a sources array")
        unique_ids(value["sources"], "id", name)
        for source in value["sources"]:
            source_url(source.get("url"), f"{name}:{source.get('id')}")
    elif name == "keyword-guides.json":
        require(isinstance(value, list), f"{name}: expected an array")
        unique_ids(value, "slug", name)
    elif name == "keywords-discovered.json":
        require(isinstance(value, dict) and isinstance(value.get("keywords"), list), f"{name}: expected a keywords array")
        require(all(isinstance(row, dict) and isinstance(row.get("keyword"), str) for row in value["keywords"]),
                f"{name}: every keyword record needs a keyword string")
    elif name == "mandi-rates.json":
        require(isinstance(value, dict) and isinstance(value.get("last_updated"), str), f"{name}: missing last_updated")


def validate_csv(path):
    lines = [line for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip() and not line.lstrip().startswith(("#", '"#'))]
    rows = list(csv.reader(io.StringIO("\n".join(lines))))
    require(rows and rows[0] and all(column.strip() for column in rows[0]), f"{path.name}: missing CSV header")
    require(len(rows[0]) == len(set(rows[0])), f"{path.name}: duplicate CSV columns")
    require(all(len(row) == len(rows[0]) for row in rows[1:]), f"{path.name}: row width differs from header")


def main():
    manifest = read_json(DATA / "manifest.json")
    require(isinstance(manifest, dict) and manifest.get("schemaVersion") == 1, "manifest.json: unsupported schemaVersion")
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
