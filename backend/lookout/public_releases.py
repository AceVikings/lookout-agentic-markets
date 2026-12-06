"""Read the fixed, public releases source without agent network access."""

import json
from datetime import datetime, timezone
from functools import lru_cache
from time import time
from urllib.request import Request, build_opener

from .agent_runtime import NoRedirect


SOURCE = "https://github.com/hiero-ledger/hiero-consensus-node/releases"
API = "https://api.github.com/repos/hiero-ledger/hiero-consensus-node/releases?per_page=5"


@lru_cache(maxsize=2)
def _releases(_bucket):
    request = Request(API, headers={"Accept": "application/vnd.github+json", "User-Agent": "Lookout-release-watch"})
    with build_opener(NoRedirect()).open(request, timeout=5) as response:
        data = response.read(262145)
    if len(data) > 262144:
        raise ValueError("Release feed is too large.")
    entries = []
    for item in json.loads(data):
        if not item["html_url"].startswith(f"{SOURCE}/tag/") or not item["published_at"]:
            continue
        entries.append({"tag": item["tag_name"][:100], "title": (item["name"] or item["tag_name"])[:200],
                        "published_at": item["published_at"], "prerelease": item["prerelease"], "source": item["html_url"]})
    return {"status": "available", "source": SOURCE, "items": entries,
            "observed_at": datetime.now(timezone.utc).isoformat()}


def release_observation():
    try:
        return _releases(int(time()) // 300)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {"status": "unavailable", "source": SOURCE}
