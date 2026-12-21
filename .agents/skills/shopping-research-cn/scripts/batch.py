"""Batch public product leads. Output is discovery evidence only, never checkout data."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import time
from urllib.parse import urlsplit, urldefrag, parse_qs

from sources import PATHS, digest, imported, parse

VERSION = "shopping-cn-1"
MAX_BYTES = 4_000_000

def validated(url, online):
    p = urlsplit(urldefrag(url)[0])
    if p.query:
        rules = {"detail.tmall.com":("/item.htm","id"),"item.taobao.com":("/item.htm","id"),
                 "mobile.yangkeduo.com":("/goods.html","goods_id")}
        path,field=rules.get(p.hostname,(None,None))
        params=parse_qs(p.query,strict_parsing=True,keep_blank_values=True)
        if (online or p.path!=path or field not in params or set(params)-{field,"sku_id","skuId"}
                or any(len(v)!=1 or not re.fullmatch("[0-9]+",v[0]) for v in params.values())
                or ("sku_id" in params and "skuId" in params)):
            raise ValueError("only canonical offline item identifiers are supported")
    if (p.scheme != "https" or not p.hostname or p.netloc != p.hostname
            or "\\" in url or re.search(r"[\s\x00-\x1f]",url)):
        raise ValueError("use canonical public HTTPS URLs without tracking or credentials")
    if online and not re.fullmatch(PATHS.get(p.hostname, r"(?!)"),p.path):
        raise ValueError("unsupported public path")
    return p.geturl()

def fetch(url):
    import requests
    with requests.get(url, timeout=(4,9), allow_redirects=False, stream=True) as response:
        if response.status_code != 200:
            return {"status":"blocked" if response.status_code in (401,403,429) else "http_"+str(response.status_code)}
        buf = bytearray()
        for chunk in response.iter_content(65536):
            buf.extend(chunk)
            if len(buf)>MAX_BYTES:
                return {"status":"oversize"}
    return parse(url,bytes(buf))

def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def save(path,data,mode="x"):
    with path.open(mode,encoding="utf-8") as f:
        json.dump(data,f,ensure_ascii=False,separators=(",",":"))

def read_cache(path,url,ttl):
    if ttl and path.is_file():
        try:
            data = load(path)
            age = time.time()-datetime.fromisoformat(data["observed"]).timestamp()
            if data["url"]==url and 0<=age<ttl*60 and data["status"]=="parsed":
                return data
        except (ValueError,TypeError,KeyError,OSError):
            pass

def online_pages(rows, cache, ttl=60, reader=fetch, delay=0.8):
    hosts = defaultdict(dict)
    errors = []
    for r in rows:
        try:
            u = validated(r["url"],True)
        except (TypeError,ValueError,KeyError,AttributeError):
            errors.append(dict(ids=[r["id"]],status="unsupported",path="skip"))
            continue
        hosts[urlsplit(u).hostname].setdefault(u,[]).append(r["id"])
    cache.mkdir(parents=True,exist_ok=True)
    def worker(urls):
        failures, last, output = 0, 0, []
        for url, ids in urls.items():
            f = cache/(digest(VERSION+url)+".json")
            data = read_cache(f,url,ttl)
            route = "cache"
            if data is None:
                if failures>=2:
                    data, route = dict(url=url,status="paused_host"),"skip"
                else:
                    time.sleep(max(0, delay-(time.monotonic()-last)))
                    route = "network"
                    try:
                        data = reader(url)
                    except (OSError,ValueError,TypeError,RecursionError,AttributeError) as e:
                        data = dict(status=type(e).__name__)
                    last = time.monotonic()
                    data.update(url=url,observed=datetime.now(timezone.utc).isoformat(timespec="seconds"))
                    if data["status"]=="parsed":
                        failures=0
                        if ttl:
                            save(f,data,"w")
                    else:
                        failures=2 if data["status"]=="blocked" else failures+1
            output.append(dict(data, ids=list(dict.fromkeys(ids)), path=route))
        return output
    with ThreadPoolExecutor(max_workers=3) as pool:
        return [x for group in pool.map(worker,hosts.values()) for x in group]+errors

def local_page(row,root):
    url=validated(row["url"],False)
    name = row.get("html") or row["records"]
    path = (root/name).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("keep local input inside task folder")
    data = parse(url,path.read_bytes()) if row.get("html") else imported(url,load(path))
    return dict(data,ids=[row["id"]],url=url,observed=row.get("observed"),path="local")

def combine(pages):
    sources, products, reviews = [], {}, []
    fingerprints, identifiers = {}, {}
    for n,page in enumerate(pages):
        sources.append({k:v for k,v in page.items() if k not in ("products","reviews")})
        for item in page.get("products",[]):
            key = item["key"]
            group = products.setdefault(key,dict(key=key,observations=[]))
            group["observations"].append(dict(source=n,**{k:v for k,v in item.items() if k!="key" and v}))
        for r in page.get("reviews",[]):
            # Shared text or platform review ID is a possible duplicate, not an extra vote.
            origin = urlsplit(page["url"]).hostname
            # Imported IDs may start at 1 on every product. Never attach
            # different texts to another listing on the strength of an ID.
            rid = (origin,r["key"],r["review_id"]) if r["review_id"] else None
            fp = r["fingerprint"]
            prior = identifiers.get(rid) or fingerprints.get(fp)
            if prior is None:
                prior = dict(fingerprint=fp,excerpt=r["excerpt"], flags=r["flags"], occurrences=[], needs_check=True)
                reviews.append(prior)
            fingerprints[fp]=prior
            if rid:
                identifiers[rid]=prior
            occurrence=dict(source=n,**{k:r[k] for k in ("key","date","variant_hint","truncated")})
            if r.get("capture_tags"):
                occurrence["capture_tags"] = r["capture_tags"]
            if prior["excerpt"]!=r["excerpt"]:
                prior["text_differs"]=True
                occurrence["excerpt"]=r["excerpt"]
                prior["flags"]=sorted(set(prior["flags"]+r["flags"]))
            prior["occurrences"].append(occurrence)
            if len({o["key"] for o in prior["occurrences"]})>1:
                prior["multiple_listings"]=True
    for group in products.values():
        vals=defaultdict(set)
        for o in group["observations"]:
            if o.get("reference_cny"):
                vals["reference_cny"].add(float(o["reference_cny"]))
            for k,v in o.get("parameters",{}).items():
                vals["param:"+k].add(str(v))
        group["conflicts"]=[k for k,v in vals.items() if len(v)>1]
        if len({o["claims"] for o in group["observations"] if o.get("claims")})>1:
            group["claims_differ"]=True
    reviews.sort(key=lambda r:(-len(r["flags"]),bool(r.get("multiple_listings"))))
    observations = [o for g in products.values() for o in g["observations"]]
    stats = dict(inputs=sum(len(p["ids"]) for p in pages), network=sum(p["path"]=="network" for p in pages),
                 cache=sum(p["path"]=="cache" for p in pages), statuses=dict(Counter(p["status"] for p in pages)),
                 product_rows=len(observations),listing_groups=len(products),
                 parameter_fields=sum(len(o.get("parameters",{})) for o in observations),
                 claim_rows=sum("claims" in o for o in observations),
                 reference_prices=sum("reference_cny" in o for o in observations),
                 ad_prices=sum(len(o.get("ads",[])) for o in observations),
                 conflicts=sum(bool(g["conflicts"]) for g in products.values()),
                 raw_reviews=sum(p.get("raw_reviews",0) for p in pages),
                 filtered_rows=sum(len(p.get("reviews",[])) for p in pages),review_groups=len(reviews),
                 shared_groups=sum(bool(r.get("multiple_listings")) for r in reviews))
    return dict(mode="leads_only",stats=stats,sources=sources,products=list(products.values()),reviews=reviews)

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input",type=Path)
    ap.add_argument("output",type=Path)
    ap.add_argument("--online",action="store_true")
    ap.add_argument("--cache",type=Path)
    ap.add_argument("--ttl",type=int,default=60,help="Reuse public leads for N minutes, 0 disables cache")
    ap.add_argument("--reviews-for",nargs="+",help="Use prior result as input and read only linked ZOL review pages by exact key")
    a=ap.parse_args()
    if a.output.exists() or a.ttl<0:
        ap.error("use a new output and a nonnegative ttl")
    start=time.monotonic()
    rows=load(a.input)
    missing=[]
    if a.reviews_for:
        if not a.online:
            ap.error("--reviews-for needs --online")
        links={g["key"]:o["feedback_url"] for g in rows["products"] for o in g["observations"]
               if o.get("feedback_url") and g["key"].startswith("zol:") and
               re.fullmatch(r"https://detail\.zol\.com\.cn/\d+/"+re.escape(g["key"][4:])+r"/review\.shtml",o["feedback_url"])}
        rows=[dict(id=k,url=links[k]) for k in a.reviews_for if k in links]
        missing=[dict(ids=[k],path="skip",status="no_review_link") for k in a.reviews_for if k not in links]
    local, remote=[],[]
    for row in rows:
        if "html" in row or "records" in row:
            local.append(local_page(row,a.input.parent))
        elif a.online:
            remote.append(row)
        else:
            ap.error("offline input needs html or records")
    if remote:
        import requests
        local.extend(online_pages(remote,a.cache or a.output.parent/"batch-cache",a.ttl))
    out=combine(local+missing)
    out["stats"]["seconds"]=round(time.monotonic()-start,3)
    save(a.output,out)
    print(json.dumps(out["stats"],ensure_ascii=False))

if __name__=="__main__":
    main()
