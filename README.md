# Peetal Data

Canonical, versioned data repository for Buypeetal. The current datasets were migrated from Buypeetal's `src/data/`; curated records remain unchanged. Buypeetal downloads the files listed in [`data/manifest.json`](data/manifest.json) before each site build, then regenerates its derived directory exports from the cluster records.

## Datasets

- `peetal-clusters.json` and `world-clusters.json`: regional craft records and their cited sources.
- `sourcing-sources.json`: source registry with coverage, review dates, supported uses and limitations.
- `mandi-rates.json` and `mandi-rates.csv`: dated benchmark data and its attribution.
- `keyword-guides.json` and `keywords-discovered.json`: buyer-guide content and keyword research.

The directory-export CSV and JSON are build outputs, not independent source datasets; Buypeetal regenerates them when it builds.

## Automation

GitHub Actions validates the manifest, JSON and CSV structure, stable record IDs, and HTTPS source URLs on pushes, pull requests and manual runs. A separate daily workflow checks whether cited public pages respond and uploads a review report. It reports availability only: it does not rewrite source records, refresh review dates, infer facts from page responses, or update market prices. Those changes require source-specific ingestion and human review.

Run the same checks locally with Python 3.12 or newer:

```sh
python scripts/validate_data.py
python scripts/audit_sources.py --output reports/source-audit.json
```

## Data changes

Edit the relevant file under `data/`, preserve each entry's provenance and limitations, and list any newly added dataset in `data/manifest.json`. The manifest is the consumer contract: Buypeetal syncs every listed JSON/CSV dataset and fails its build if required files or valid JSON are missing. Its local `src/data/` copies are build inputs, not the canonical editing location.

Public visibility makes these files fetchable without credentials; it does not grant additional reuse rights. Respect the source terms and the notices embedded in individual datasets. Availability checks are not factual, supplier, safety, legal or price verification.
