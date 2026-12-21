"""Optional, read-only Haina batch queries. Never emits qualified purchase offers."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError

HOST = "https://gw-openapi.zhidemai.com/"
# Rough cost in thousandths of CNY before free allowance. Verify against provider.
ROUTES = {
    "search": ("product/v1", 3, 900),
    "deals": ("hj-search/discount/v2", 6, 900),
    "sku": ("kg_sku/api/v1/search", 5, 900),
    "params": ("kg_parameter/api/v1/search", 5, 86400),
    "comments": ("kg_comment/api/v1/search", 8, 86400),
}
KEY = "HAINA_API_KEY"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def query_api(tool, query, key):
    data = (dict(product_query=query, request_from="haina", question_id="debug")
            if tool in ("search", "deals") else dict(query=query))
    req = Request(HOST + ROUTES[tool][0], json.dumps(data).encode(),
                  {"x-api-key": key, "Content-Type": "application/json"})
    with build_opener(NoRedirect()).open(req, timeout=30) as res:
        body = res.read(4_000_001)
    if len(body) > 4_000_000 or key.encode() in body:
        raise ValueError("unsafe response")
    return json.loads(body)


def scrub(obj):
    if isinstance(obj, list):
        return [scrub(v) for v in obj]
    if isinstance(obj, dict):
        return {k: scrub(v) for k, v in obj.items()
                if k.lower() not in {"token", "x-api-key", "nickname", "user_id", "cookie",
                                     "pictures", "main_picture", "avatar", "username"}}
    if isinstance(obj, str) and obj.startswith(("http:", "https:")):
        u = urlsplit(obj)
        if u.scheme != "https" or not u.hostname or u.username or u.password:
            return None
        if u.query or u.fragment:
            # Avoid passing a truncated link off as an exact item link.
            return {"host": u.hostname, "resolve_manually": True}
        return urlunsplit(u)
    return obj


def extract(tool, payload):
    if tool in ("search", "deals"):
        if str(payload.get("error_code")) != "0":
            raise ValueError("provider error")
        rows = payload["data"]["rows"]
        fields = {"title", "url", "page_price", "price", "price_tags", "price_info_180_days",
                  "shop_name", "mall_name", "brand_name", "article_id", "pubdate", "coupon",
                  "product_buy_step", "activity", "digital_price", "promotional_info"}
    else:
        if payload.get("success") is not True:
            raise ValueError("provider error")
        rows = payload["search_result"]
        fields = {"entity_name", {"sku": "sku_result", "params": "entity_parameter",
                                  "comments": "entity_comments"}[tool]}
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ValueError("unexpected response")
    clean = [scrub({k: v for k, v in r.items() if k in fields}) for r in rows]
    if not all(clean):
        raise ValueError("unknown fields")
    return clean


def plan(jobs):
    if not isinstance(jobs, list) or not jobs:
        raise ValueError("expected a nonempty list")
    result = {}
    for job in jobs:
        if not isinstance(job, dict) or set(job) != {"tool", "query"}:
            raise ValueError("each job needs only tool and query")
        tool, q = job["tool"], job["query"]
        if not isinstance(tool, str) or tool not in ROUTES or not isinstance(q, str):
            raise ValueError("invalid tool or query")
        q = " ".join(q.split())
        if not 1 <= len(q) <= 100 or any(s in q.lower() for s in ("://", "@", "token=", "api_key")):
            raise ValueError("use short product names only")
        result[tool, q] = None
    return list(result)


def run(jobs, *, online=False, previous=None, limit=20, fetch=query_api, pause=time.sleep):
    work = plan(jobs)
    cache = {}
    if previous and previous.get("mode") == "leads_only" and previous.get("provider") == "haina":
        for entry in previous["results"]:
            if entry.get("state") != "ok":
                continue
            t = datetime.fromisoformat(entry["observed"])
            if t.tzinfo and 0 <= time.time() - t.timestamp() < ROUTES[entry["tool"]][2]:
                cache[entry["tool"], entry["query"]] = entry
    key = os.environ.get(KEY, "").strip() if online else ""
    calls = cost = hits = 0
    results = []
    stop = None
    for tool, query in work:
        entry = dict(tool=tool, query=query)
        results.append(entry)
        if (tool, query) in cache:
            hits += 1
            entry.update(cache[tool, query], cached=True)
            continue
        if not online or not key or stop or calls >= limit:
            entry["state"] = ("preview" if not online else "no_key" if not key
                              else stop or "limit")
            continue
        if calls:
            pause(1)
        calls += 1
        cost += ROUTES[tool][1]
        try:
            rows = extract(tool, fetch(tool, query, key))
            if key in json.dumps(rows, ensure_ascii=False):
                raise ValueError("unexpected secret")
            entry.update(state="ok" if rows else "empty", rows=rows,
                         observed=datetime.now(timezone.utc).isoformat(), cached=False)
        except HTTPError as exc:
            entry["state"] = "http_" + str(exc.code)
            if exc.code in (401, 403, 429) or 300 <= exc.code < 400:
                stop = "stopped"
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
            entry["state"] = "unverified"
            stop = "stopped"
    return dict(provider="haina", mode="leads_only", input_count=len(jobs),
                distinct=len(work), calls=calls, cache_hits=hits,
                estimated_cny_before_allowance=f"{cost/1000:.3f}", results=results)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("jobs", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--reuse", type=Path)
    ap.add_argument("--online", action="store_true")
    ap.add_argument("--limit", type=int, default=20)
    a = ap.parse_args()
    if a.output.exists() or not 1 <= a.limit <= 100:
        ap.error("choose a new output and a limit from 1 to 100")
    def read(path):
        return json.loads(path.read_text(encoding="utf-8-sig"))
    doc = run(read(a.jobs), online=a.online, previous=read(a.reuse) if a.reuse else None,
              limit=a.limit)
    with a.output.open("x", encoding="utf8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    print(json.dumps({k: v for k, v in doc.items() if k != "results"}))
    print("states:", ", ".join(sorted({r["state"] for r in doc["results"]})))
    if a.online and any(r["state"] not in ("ok", "empty") for r in doc["results"]):
        sys.exit(2)


if __name__ == "__main__":
    main()
