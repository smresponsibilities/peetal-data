"""Check source-page availability; never infer or rewrite source facts."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
import ipaddress
import json
import os
from pathlib import Path
import socket
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
CLUSTER_DATASETS = ("peetal-clusters.json", "world-clusters.json")
STALE_REVIEW_DAYS = 90
HISTORY_LIMIT = 30
CHALLENGE_TEXTS = ("verify you are human", "just a moment...", "captcha", "access denied",
                   "testing whether you are a human visitor")
RESTRICTED_HTTP_STATUSES = (401, 403, 429)


def public_url(url):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ValueError("Sources must use public HTTPS URLs")
    addresses = socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
        raise ValueError("Source did not resolve to a public address")
    return url


class PublicRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, public_url(newurl))


def source_urls():
    urls = set()
    for filename in CLUSTER_DATASETS:
        dataset = json.loads((DATA / filename).read_text(encoding="utf-8-sig"))
        for row in dataset["clusters"]:
            urls.update(source["url"] for source in row.get("sources", []))
    library = json.loads((DATA / "sourcing-sources.json").read_text(encoding="utf-8-sig"))
    urls.update(source["url"] for source in library["sources"])
    return sorted(urls)


def availability_for(status, body):
    challenged = any(text in body.lower() for text in CHALLENGE_TEXTS)
    if status in RESTRICTED_HTTP_STATUSES or challenged:
        return "challenge-or-restricted"
    if status >= 400:
        return "http-error"
    return "responded"


def check(url):
    try:
        public_url(url)
        request = urllib.request.Request(url, headers={
            "User-Agent": "Peetal-data source availability audit/1.0",
            "Range": "bytes=0-8191",
        })
        opener = urllib.request.build_opener(PublicRedirect())
        with opener.open(request, timeout=15) as response:
            body = response.read(8192).decode("utf-8", errors="replace")
            return {"url": url, "status": response.status,
                    "availability": availability_for(response.status, body),
                    "contentVerified": False}
    except urllib.error.HTTPError as error:
        try:
            body = error.read(8192).decode("utf-8", errors="replace")
        except (OSError, ValueError, AttributeError):
            body = ""
        return {"url": url, "status": error.code,
                "availability": availability_for(error.code, body),
                "contentVerified": False}
    except (OSError, ValueError, urllib.error.URLError, TimeoutError):
        return {"url": url, "status": None, "availability": "unavailable-or-blocked", "contentVerified": False}


def affected_records():
    affected = {}
    for filename in CLUSTER_DATASETS:
        dataset = json.loads((DATA / filename).read_text(encoding="utf-8-sig"))
        for row in dataset["clusters"]:
            for index, source in enumerate(row.get("sources", [])):
                url = source.get("url")
                if not url:
                    continue
                affected.setdefault(url, []).append({
                    "dataset": filename,
                    "record": row.get("slug"),
                    "field": f"sources[{index}]",
                    "accessStatus": source.get("accessStatus"),
                    "checkedAt": source.get("checkedAt"),
                })
    library = json.loads((DATA / "sourcing-sources.json").read_text(encoding="utf-8-sig"))
    for source in library.get("sources", []):
        url = source.get("url")
        if not url:
            continue
        affected.setdefault(url, []).append({
            "dataset": "sourcing-sources.json",
            "record": source.get("id"),
            "field": "sources",
            "accessStatus": source.get("accessStatus"),
            "checkedAt": source.get("checkedAt"),
        })
    return affected


def review_records():
    reviews = []
    for filename in CLUSTER_DATASETS:
        dataset = json.loads((DATA / filename).read_text(encoding="utf-8-sig"))
        for row in dataset["clusters"]:
            if row.get("reviewed"):
                reviews.append({
                    "dataset": filename,
                    "record": row.get("slug"),
                    "field": "reviewed",
                    "date": row["reviewed"],
                })
            for index, source in enumerate(row.get("sources", [])):
                if source.get("checkedAt"):
                    reviews.append({
                        "dataset": filename,
                        "record": row.get("slug"),
                        "field": f"sources[{index}].checkedAt",
                        "date": source["checkedAt"],
                    })
    library = json.loads((DATA / "sourcing-sources.json").read_text(encoding="utf-8-sig"))
    for source in library.get("sources", []):
        if source.get("checkedAt"):
            reviews.append({
                "dataset": "sourcing-sources.json",
                "record": source.get("id"),
                "field": "checkedAt",
                "date": source["checkedAt"],
            })
    return reviews


def record_key(item):
    return f"{item['dataset']}#{item['record']}"


def record_line(dataset, record):
    if dataset not in (*CLUSTER_DATASETS, "sourcing-sources.json"):
        return None
    field = "id" if dataset == "sourcing-sources.json" else "slug"
    needle = f'"{field}": {json.dumps(record, ensure_ascii=False)}'
    try:
        lines = (DATA / dataset).read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return None
    for line_number, line in enumerate(lines, start=1):
        if line.strip().startswith(needle):
            return line_number
    return None


def record_link(dataset, record):
    line = record_line(dataset, record)
    anchor = f"#L{line}" if line else ""
    target = f"data/{dataset}{anchor}"
    repository = os.environ.get("GITHUB_REPOSITORY")
    revision = os.environ.get("GITHUB_SHA")
    if repository and revision:
        return f"https://github.com/{repository}/blob/{revision}/{target}"
    return f"../{target}"


def stale_reviews(reviews, checked_on, days=STALE_REVIEW_DAYS):
    stale = []
    for item in reviews:
        try:
            reviewed_on = date.fromisoformat(item["date"])
        except (KeyError, TypeError, ValueError):
            continue
        age = (checked_on - reviewed_on).days
        if age > days:
            stale.append({**item, "ageDays": age})
    return stale


def previous_checks(history_path):
    try:
        history = json.loads(history_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    checks = history.get("checks") if isinstance(history, dict) else None
    if not isinstance(checks, dict):
        return {}
    previous = {}
    for url, entries in checks.items():
        if isinstance(entries, list) and entries:
            previous[url] = entries[-1]
    return previous


def record_history(history_path, report):
    try:
        history = json.loads(history_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        history = {}
    checks = history.get("checks") if isinstance(history, dict) else None
    if not isinstance(checks, dict):
        checks = {}
    for result in report["results"]:
        entries = checks.setdefault(result["url"], [])
        if not isinstance(entries, list):
            entries = []
            checks[result["url"]] = entries
        entries.append({
            "checkedAt": report["checkedAt"],
            "availability": result.get("availability"),
            "status": result.get("status"),
        })
        del entries[:-HISTORY_LIMIT]
    history_path.parent.mkdir(parents=True, exist_ok=True)
    history_path.write_text(json.dumps({
        "updatedAt": report["checkedAt"],
        "checks": checks,
    }, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def build_digest(report, affected, reviews, previous=None, checked_on=None):
    checked_on = checked_on or date.fromisoformat(report["checkedAt"][:10])
    previous = previous or {}
    source_records = {}
    http_errors = []
    challenge_pages = []
    transport_failures = []
    partial_registry = []
    for result in report["results"]:
        url = result["url"]
        availability = result.get("availability")
        records = affected.get(url, [])
        for record in records:
            if record["dataset"] == "sourcing-sources.json" and record.get("accessStatus") == "partial":
                partial_registry.append({
                    "record": record["record"], "url": url, "availability": availability,
                    "status": result.get("status"), "checkedAt": record.get("checkedAt"),
                })
        if availability == "responded":
            continue
        finding = {
            "url": url,
            "status": result.get("status"),
            "availability": availability,
            "previousCheck": previous.get(url),
            "records": records,
        }
        if availability == "challenge-or-restricted":
            challenge_pages.append(finding)
        elif result.get("status") is None:
            transport_failures.append(finding)
        else:
            http_errors.append(finding)
        for record in records:
            entry = source_records.setdefault(record_key(record), {
                "dataset": record["dataset"],
                "record": record["record"],
                "link": record_link(record["dataset"], record["record"]),
                "issues": [],
            })
            entry["issues"].append({
                "url": url,
                "status": result.get("status"),
                "availability": availability,
                "previousCheck": previous.get(url),
            })
    stale = stale_reviews(reviews, checked_on)
    for item in stale:
        entry = source_records.setdefault(record_key(item), {
            "dataset": item["dataset"],
            "record": item["record"],
            "link": record_link(item["dataset"], item["record"]),
            "issues": [],
        })
        entry["issues"].append({
            "staleReview": item["date"],
            "ageDays": item["ageDays"],
            "field": item["field"],
        })
    return {
        "checkedAt": report["checkedAt"],
        "checkedOn": checked_on.isoformat(),
        "uniqueUrls": report["uniqueUrls"],
        "availabilityCounts": report["availabilityCounts"],
        "staleReviewDays": STALE_REVIEW_DAYS,
        "notice": report["notice"],
        "sourceRecords": sorted(source_records.values(), key=lambda item: (item["dataset"], item["record"])),
        "staleReviews": sorted(stale, key=lambda item: (item["dataset"], item["record"], item["field"])),
        "httpErrors": http_errors,
        "transportFailures": transport_failures,
        "partialRegistry": sorted(partial_registry, key=lambda item: item["record"]),
        "challengePages": challenge_pages,
        "factsChanged": False,
    }


def render_digest(digest):
    lines = [
        f"# Source review digest - {digest['checkedOn']}",
        "",
        f"Checked {digest['uniqueUrls']} unique URLs. No curated claims, review dates or rates were changed.",
        "",
        "## Summary",
        "",
    ]
    if digest["availabilityCounts"]:
        for key in sorted(digest["availabilityCounts"]):
            lines.append(f"- {key}: {digest['availabilityCounts'][key]}")
    else:
        lines.append("- No URLs checked")
    lines += ["", "## By source record", ""]
    if digest["sourceRecords"]:
        for entry in digest["sourceRecords"]:
            lines.append(f"### {entry['dataset']} · {entry['record']}")
            lines.append("")
            lines.append(f"Record: [{entry['dataset']}#{entry['record']}]({entry['link']})")
            for issue in entry["issues"]:
                if "staleReview" in issue:
                    lines.append(f"- Stale review date: {issue['staleReview']} ({issue['ageDays']} days, {issue['field']})")
                else:
                    status = f"HTTP {issue['status']}" if issue["status"] is not None else "no HTTP status"
                    previous = issue.get("previousCheck")
                    previous_text = ""
                    if previous:
                        previous_text = f"; previous check {previous.get('checkedAt')}: {previous.get('availability')}"
                    lines.append(f"- {issue['availability']} ({status}) — {issue['url']}{previous_text}")
            lines.append("")
    else:
        lines += ["None.", ""]
    lines += ["## Stale review dates", ""]
    if digest["staleReviews"]:
        for item in digest["staleReviews"]:
            lines.append(f"- {item['dataset']}#{item['record']} · {item['field']} · {item['date']} ({item['ageDays']} days)")
    else:
        lines.append("None.")
    for heading, findings in (
        ("HTTP errors", digest["httpErrors"]),
        ("No HTTP response (not evidence of a missing page)", digest["transportFailures"]),
        ("Challenge pages", digest["challengePages"]),
    ):
        lines += ["", f"## {heading}", ""]
        if not findings:
            lines.append("None.")
        for finding in findings:
            code = finding["status"]
            status = f"HTTP {code}" if code is not None else "no HTTP status"
            if heading == "HTTP errors":
                if 500 <= code < 600:
                    status += "; server error, recheck before replacing"
                elif code in (404, 410):
                    status += "; review the cited page or a primary-source successor"
            records = ", ".join(sorted({f"{r['dataset']}#{r['record']}" for r in finding["records"]})) or "no affected record linked"
            lines.append(f"- {finding['url']} — {finding['availability']} ({status}) · affected: {records}")

    lines += ["", "## Registry entries still awaiting content review", "",
              "A responding URL can still be partial. This queue never changes a source’s review status.", ""]
    if not digest["partialRegistry"]:
        lines.append("None in the checked URLs.")
    for row in digest["partialRegistry"]:
        code = row["status"]
        status = f"HTTP {code}" if code is not None else "no HTTP status"
        lines.append(f"- {row['record']} · {row['availability']} ({status}) · {row['url']}")
    lines += ["", "## Notice", "", digest["notice"], ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "reports/source-audit.json")
    parser.add_argument("--digest", type=Path, default=ROOT / "reports/source-review-digest.md")
    parser.add_argument("--history", type=Path, default=ROOT / "reports/source-audit-history.json")
    args = parser.parse_args()

    urls = source_urls()
    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(check, urls))
    counts = {}
    for result in results:
        counts[result["availability"]] = counts.get(result["availability"], 0) + 1

    report = {
        "checkedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "uniqueUrls": len(urls),
        "availabilityCounts": counts,
        "results": results,
        "notice": "HTTP availability is not factual verification. Challenge pages are not bypassed. Source facts, review dates and market data are never changed by this audit.",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    previous = previous_checks(args.history)
    digest = build_digest(report, affected_records(), review_records(), previous)
    args.digest.parent.mkdir(parents=True, exist_ok=True)
    args.digest.write_text(render_digest(digest), encoding="utf-8")
    record_history(args.history, report)
    print(f"Checked {len(urls)} unique URLs; availability counts: {counts}. Digest: {args.digest}. No source facts were changed.")


if __name__ == "__main__":
    main()
