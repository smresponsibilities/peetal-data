"""Print a review inventory for the tracked source registry, never a deposit."""
import hashlib
import json
import subprocess
from collections import Counter

PATH = "data/sourcing-sources.json"


def inventory(content: bytes, commit: str) -> dict:
    registry = json.loads(content)
    sources = registry["sources"]
    if not isinstance(sources, list) or not sources:
        raise ValueError("expected nonempty sources list")
    ids = [row["id"] for row in sources]
    if any(not isinstance(key, str) or not key.strip() for key in ids) or len(set(ids)) != len(ids):
        raise ValueError("source identifiers must be nonempty and unique")
    types = Counter(row["sourceType"] for row in sources)
    return {
        "status": "REVIEW_ONLY",
        "scope": PATH,
        "gitCommit": commit,
        "sha256": hashlib.sha256(content).hexdigest(),
        "bytes": len(content),
        "sourceCount": len(sources),
        "sourceTypes": dict(sorted(types.items())),
        "registryReviewDate": registry["reviewDate"],
        "rightsDecision": "not_assessed",
        "depositAuthorized": False,
    }


def main() -> None:
    # Both reads come from the same immutable tree, even on a dirty checkout.
    commit = subprocess.check_output(["git", "rev-parse", "--verify", "HEAD^{commit}"], text=True).strip()
    content = subprocess.check_output(["git", "show", f"{commit}:{PATH}"])
    print(json.dumps(inventory(content, commit), indent=2))


if __name__ == "__main__":
    main()
