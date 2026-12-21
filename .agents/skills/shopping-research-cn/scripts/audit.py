"""Offline comparison of exact, selected domestic retail offers. Python 3.10+."""
import argparse
import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit, parse_qs


def listing_error(q):
    """Require a canonical public link. Bind IDs only where the URL encodes them."""
    url = q.get("url")
    if not isinstance(url, str) or re.search(r"[\s\\\x00-\x1f]", url):
        return "bad_url"
    try:
        u = urlsplit(url)
        host = u.hostname or ""
        if u.scheme != "https" or not host or u.netloc.lower() != host or u.fragment:
            return "bad_url"
        params = parse_qs(u.query, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        return "bad_url"
    family = platform_key(str(q.get("platform","")))
    hosts = {"item.jd.com":"jd","item.m.jd.com":"jd","item.taobao.com":"taobao",
             "detail.tmall.com":"tmall","mobile.yangkeduo.com":"pdd"}
    vendor = hosts.get(host)
    if (vendor or family in hosts.values()) and vendor != family:
        return "wrong_platform_or_link"
    if vendor == "jd":
        pattern = r"/([0-9]+)\.html" if host=="item.jd.com" else r"/product/([0-9]+)\.html"
        m = re.fullmatch(pattern, u.path)
        if not m or params or m[1] != q.get("sku"):
            return "sku_url_mismatch"
    elif vendor:
        field = "goods_id" if vendor=="pdd" else "id"
        path = "/goods.html" if vendor=="pdd" else "/item.htm"
        pid = q.get("product_id")
        if (u.path != path or not isinstance(pid,str) or not re.fullmatch("[0-9]+",pid)
                or params.get(field)!=[pid] or set(params)-{field,"skuId","sku_id"}):
            return "product_url_mismatch"
        for k in ("skuId","sku_id"):
            if k in params and params[k]!=[q.get("sku")]:
                return "sku_url_mismatch"
    elif params:
        return "remove_tracking_or_check_link"
    if (vendor!="jd" or "variant_verified" in q) and q.get("variant_verified") is not True:
        return "verify_link_and_variant"
    return None


def positive_int(x):
    return type(x) is int and x > 0


def non_live(x):
    return any(x.get(k) for k in ("mode","replay","test","simulated","demo","synthetic","example"))


def platform_key(name):
    name = name.strip().casefold()
    return {"京东":"jd","jd.com":"jd","京东自营":"jd","天猫":"tmall",
            "淘宝":"taobao","拼多多":"pdd"}.get(name,name)


def known(x):
    return isinstance(x, str) and x.strip().lower() not in {
        "", "unknown", "?", "待核", "待确认", "未知", "-", "null", "未核", "不详"
    }


def time_at(x):
    t = datetime.fromisoformat(str(x).replace("Z", "+00:00"))
    if t.utcoffset() is None:
        raise ValueError("timezone needed")
    return t


def amount(x):
    d = Decimal(str(x))
    if not d.is_finite() or d < 0 or d.quantize(Decimal("0.01")) != d:
        raise ValueError("invalid CNY")
    return d


def fact(q, k):
    value = q.get(k)
    try:
        if k in ("shipping", "payable", "mandatory"):
            return format(amount(value), ".2f")
        if k == "ends" and value:
            return time_at(value).astimezone(timezone.utc).isoformat()
    except (ValueError, InvalidOperation, OverflowError):
        pass
    return value


def audit(data, now):
    region = data["region"]
    gates = data["required"]
    ttl = data.get("ttl_minutes", 60)
    cap = None if data.get("max_cny") is None else amount(data["max_cny"])
    if not known(region) or type(ttl) is not int or ttl <= 0:
        raise ValueError("need region and valid freshness window")
    if not isinstance(gates, list) or not all(map(known, gates)) or len(set(gates)) != len(gates):
        raise ValueError("required must be a unique list of hard requirements")
    targets = {}
    for t in data["targets"]:
        name, spec = t["id"], t["spec"]
        if not known(name) or name in targets or not {"model", "version"} <= spec.keys():
            raise ValueError("provide unique id, model and version")
        if not all(known(k) and known(v) for k, v in spec.items()):
            raise ValueError("resolve target variant before comparing prices")
        if not all(positive_int(t.get(k)) for k in ("quantity","pack_size")):
            raise ValueError("target needs integer quantity and pack_size")
        if "unit" in t and not known(t["unit"]):
            raise ValueError("invalid unit")
        if set(t["gates"]) - set(gates) or set(t["gates"].values()) - {"pass", "unknown", "fail"}:
            raise ValueError("check requirements and gate labels")
        targets[name] = t

    rows, groups = [], defaultdict(list)
    owners = defaultdict(set)
    for i, q in enumerate(data["quotes"], 1):
        key = q["target"]
        target = targets[key]
        reasons = []
        if non_live(data) or non_live(q) or non_live(target):
            reasons.append("non_live_input")
        row = dict(row=i, target=key, reasons=reasons)
        rows.append(row)
        if q.get("spec") != target["spec"]:
            reasons.append("wrong_variant")
        if q.get("region") != region:
            reasons.append("wrong_region")
        listing = tuple(q.get(s) for s in ("platform", "seller", "sku"))
        if not all(known(x) and x==x.strip() for x in listing):
            reasons.append("unbound_listing")
        else:
            listing = (platform_key(listing[0]), listing[1].strip(), listing[2].strip())
        problem = listing_error(q)
        if problem:
            reasons.append(problem)
        # An explicitly unavailable SKU may no longer be selectable. It can
        # retire its own price only after all listing checks have succeeded.
        sold = q.get("stock") in ("sold_out", "unavailable", "out_of_stock")
        if (q.get("selected") is not True and not sold) or q.get("source") not in ("selected", "checkout", "authorized_feed"):
            reasons.append("not_selected")
        for k in ("quantity","pack_size"):
            if not positive_int(q.get(k)) or q[k] != target[k]:
                if not (sold and q.get(k) is None):
                    reasons.append("wrong_"+k)
        if target.get("unit") != q.get("unit") and not (sold and not q.get("unit")):
            reasons.append("wrong_unit")
        try:
            at = time_at(q.get("observed"))
            age = (now - at).total_seconds()
            if age < 0 or age > ttl * 60:
                reasons.append("future" if age < 0 else "stale")
            if not reasons:
                fields = ("stock", "deliverable", "currency", "terms", "limited", "ends",
                          "payable", "shipping", "mandatory")
                facts = ("sold_out",) if sold else tuple(fact(q,k) for k in fields)
                groups[(key, *listing)].append((at, row, facts))
                owners[(listing[0],listing[2])].add(key)
        except ValueError:
            reasons.append("bad_time")
        if q.get("stock") != "available":
            reasons.append("sold_out" if sold else "unknown_stock")
        if q.get("deliverable") is not True:
            reasons.append("no_delivery" if q.get("deliverable") is False else "unknown_delivery")
        if q.get("currency") != "CNY":
            reasons.append("currency")
        if q.get("terms") not in ("public", "eligible"):
            reasons.append("conditional")
        if type(q.get("limited")) is not bool or (q.get("limited") and not q.get("ends")):
            reasons.append("unknown_end")
        if q.get("ends"):
            try:
                if time_at(q["ends"]) <= now:
                    reasons.append("expired")
            except ValueError:
                reasons.append("unknown_end")
        try:
            price = amount(q.get("payable"))
            if price == 0:
                raise ValueError()
            total = price + amount(q.get("shipping")) + amount(q.get("mandatory"))
            row["observed_total"] = format(total, ".2f")
            if target.get("unit") and not reasons:
                row["per_unit_cny"] = format(total/(target["quantity"]*target["pack_size"]), ".4f")
            if cap is not None and total > cap:
                reasons.append("over_budget")
        except (ValueError, InvalidOperation):
            reasons.append("incomplete_cost")

    # One snapshot per listing. A new stock failure also invalidates an older deal.
    for (_,platform,_,sku),observations in groups.items():
        if len(owners[platform,sku])>1:
            for _,row,_ in observations:
                row["reasons"].append("ambiguous_sku")
        newest = max(at for at, _, _ in observations)
        unique = {}
        for at, row, facts in observations:
            if at < newest:
                row["reasons"].append("superseded")
                continue
            signature = json.dumps(facts, sort_keys=True)
            if signature in unique:
                row["reasons"].append("duplicate")
                row["duplicate_of"] = unique[signature]["row"]
            else:
                unique[signature] = row
        if len(unique) > 1:
            for row in unique.values():
                row["reasons"].append("resolve_conflict")

    usable = defaultdict(list)
    for r in rows:
        if not r["reasons"]:
            usable[r["target"]].append((Decimal(r["observed_total"]), r["row"]))
    summary = []
    for name, t in targets.items():
        failed = [k for k in gates if t["gates"].get(k) == "fail"]
        unsure = [k for k in gates if t["gates"].get(k, "unknown") == "unknown"]
        options = sorted(usable[name])
        state = ("exclude" if failed else "verify_fit" if unsure else
                 "verify_offer" if not options else "compare")
        out = dict(id=name, status=state, failed=failed, unknown=unsure)
        if state == "compare":
            out["usable_rows"] = [i for _, i in options]
            out["lowest_row"] = options[0][1]
        summary.append(out)
    return dict(as_of=now.isoformat(), summary=summary, rows=rows,
                ambiguous_skus=sorted([list(k) for k,v in owners.items() if len(v)>1]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--as-of", help="offset timestamp for replay only")
    parser.add_argument("--feeds", nargs="+", type=Path, help="Append normalized quote arrays in file order")
    args = parser.parse_args()
    now = time_at(args.as_of) if args.as_of else datetime.now(timezone.utc)
    data = json.loads(args.input.read_text(encoding="utf-8-sig"))
    origins = []
    for file in args.feeds or []:
        batch = json.loads(file.read_text(encoding="utf-8-sig"))
        if not isinstance(batch,list) or any(not isinstance(q,dict) or "target" not in q for q in batch):
            parser.error("expected a normalized quote array, not product leads")
        start = len(data.setdefault("quotes",[]))
        if batch:
            origins.append(dict(file=file.name, first=start+1, last=start+len(batch)))
        data["quotes"].extend(batch)
    result = audit(data, now)
    if origins:
        result["feeds"] = origins
    result["mode"] = "replay" if args.as_of else "audit"
    with args.output.open("x", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps(result["summary"], ensure_ascii=False))
