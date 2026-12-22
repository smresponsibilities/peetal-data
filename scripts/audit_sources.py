"""Check source-page availability; never infer or rewrite source facts."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import ipaddress
import json
from pathlib import Path
import socket
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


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
    for filename in ("peetal-clusters.json", "world-clusters.json"):
        dataset = json.loads((DATA / filename).read_text(encoding="utf-8-sig"))
        for row in dataset["clusters"]:
            urls.update(source["url"] for source in row.get("sources", []))
    library = json.loads((DATA / "sourcing-sources.json").read_text(encoding="utf-8-sig"))
    urls.update(source["url"] for source in library["sources"])
    return sorted(urls)


def check(url):
    try:
        public_url(url)
        request = urllib.request.Request(url, headers={
            "User-Agent": "Peetal-data source availability audit/1.0",
            "Range": "bytes=0-8191",
        })
        opener = urllib.request.build_opener(PublicRedirect())
        with opener.open(request, timeout=15) as response:
            body = response.read(8192).decode("utf-8", errors="replace").lower()
            challenged = any(text in body for text in ("verify you are human", "just a moment...", "captcha", "access denied"))
            return {"url": url, "status": response.status,
                    "availability": "challenge-or-restricted" if challenged else "responded",
                    "contentVerified": False}
    except urllib.error.HTTPError as error:
        return {"url": url, "status": error.code,
                "availability": "restricted" if error.code in (401, 403, 429) else "http-error",
                "contentVerified": False}
    except (OSError, ValueError, urllib.error.URLError, TimeoutError):
        return {"url": url, "status": None, "availability": "unavailable-or-blocked", "contentVerified": False}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "reports/source-audit.json")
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
    print(f"Checked {len(urls)} unique URLs; availability counts: {counts}. No source facts were changed.")


if __name__ == "__main__":
    main()
