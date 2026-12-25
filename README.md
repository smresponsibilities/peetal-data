# Peetal Data

Canonical, versioned data repository for Buypeetal. The current datasets were migrated from Buypeetal's `src/data/`; curated records remain unchanged. Buypeetal downloads the files listed in [`data/manifest.json`](data/manifest.json) before each site build, then regenerates its derived directory exports from the cluster records.

## Datasets

- [Indian cluster records](data/peetal-clusters.json) and [world cluster records](data/world-clusters.json): regional craft records and their cited sources. Browse the [Indian craft directory](https://buypeetal.com/clusters/) or [world directory](https://buypeetal.com/clusters/world/).
- `sourcing-sources.json`: source registry with coverage, review dates, supported uses and limitations.
- `mandi-rates.json` and `mandi-rates.csv`: explicit unavailable status; the previous unsupported benchmark snapshot has been withdrawn.
- `metal-benchmarks.json`: separately attributed monthly World Bank Pink Sheet benchmarks; not supplier quotations.
- [Buyer-guide records](data/keyword-guides.json) generate the [public buyer guides](https://buypeetal.com/guides/). [Discovered keywords](data/keywords-discovered.json) are research inputs, not published guides or evidence of search demand.

Each buyer guide needs a stable lowercase, hyphen-separated slug, title, H1 and description. Links from one generated guide to another must resolve to a guide in the same export. These checks protect published routes and page metadata; they do not measure indexing or rankings.

The directory-export and source-registry CSV and JSON files are build outputs, not independent source datasets; Buypeetal regenerates them when it builds.

## Automation

GitHub Actions validates the manifest, JSON and CSV structure, stable record IDs, HTTPS source URLs, and any cluster citation `sourceId` links against the canonical source registry on pushes, pull requests and manual runs. A separate daily workflow checks every citation URL stored in the cluster datasets — Indian and international records alike — plus the source registry, then uploads the full availability report, a concise source-review digest grouped by source record, stale review date, HTTP error and challenge page, and a bounded per-URL check history. It reports availability only: it does not rewrite source records, refresh review dates, infer facts from page responses, or update market prices. Those changes require source-specific ingestion and human review.

Run the same checks locally with Python 3.12 or newer. Import a fresh World Bank Pink Sheet snapshot separately; the importer refuses future-dated, stale, malformed or unit-ambiguous workbooks and leaves the existing snapshot untouched when rejected.

```sh
python scripts/import_world_bank_metals.py
python scripts/validate_data.py
python -m unittest discover -s tests
python scripts/audit_sources.py --output reports/source-audit.json
```

The metal importer uses only the World Bank's public monthly workbook and Python's standard library. It records the workbook publication date separately from each observation month and never overwrites `mandi-rates.json` or `mandi-rates.csv`.

## Data changes

Edit the relevant file under `data/`, preserve each entry's provenance and limitations, and list any newly added dataset in `data/manifest.json`. The manifest is the consumer contract: Buypeetal syncs every listed JSON/CSV dataset and fails its build if required files or valid JSON are missing. Its local `src/data/` copies are build inputs, not the canonical editing location.

Public visibility makes these files fetchable without credentials; it does not grant additional reuse rights. Respect the source terms and the notices embedded in individual datasets. Availability checks are not factual, supplier, safety, legal or price verification.
