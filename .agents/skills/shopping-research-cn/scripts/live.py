"""Plan a JD pass and reconcile redacted captureJD batches. No login, web access or price approval."""
import argparse
import json
import re
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from audit import time_at, amount, known
from batch import combine
from sources import review, price

def norm(s):
    return " ".join(unicodedata.normalize("NFC", s).split())

def plan(config):
    if not known(config["region"]):
        raise ValueError("city required")
    by_sku = {}
    for row in config["targets"]:
        sku = row["sku"]
        if not isinstance(sku,str) or not re.fullmatch(r"\d{5,18}",sku):
            raise ValueError("need an observed numeric SKU string")
        v = norm(row["version"])
        if not known(v) or row.get("reviews","") not in ("","普通","差评","追评","中评","差评追评","差评中评","追评中评","差评追评中评"):
            raise ValueError("version or review mode invalid")
        prior = by_sku.get(sku)
        if prior and (prior["version"] != v or any(prior.get(k)!=row.get(k) for k in ("previous","threshold","name"))):
            raise ValueError("conflicting specifications or baseline for "+sku)
        modes = row.get("reviews","") + (prior or {}).get("reviews","")
        modes = "".join(k for k in ("差评","追评","中评") if k in modes) or ("普通" if modes else "")
        by_sku[sku] = dict(row,version=v,reviews=modes)
    return by_sku

def queue(items):
    return [[x["sku"],x["version"],x["reviews"]] for x in items]

def inspect(row,target,city,now,ttl):
    reasons = []
    def flag(test, reason):
        if test:
            reasons.append(reason)
    end = time_at(row["end"])
    at = time_at(row["at"])
    flag(not (at <= end <= now) or (now-at).total_seconds() > ttl*60, "time")
    a = row["first"]
    title, selected, region, qty, prices, panel, eta, no, freight, blocked = a
    if not all(isinstance(v,list) and all(isinstance(x,str) for x in v) for v in (selected,prices,freight)):
        raise ValueError("wrong fields")
    flag(row.get("actual") != target["sku"] or row.get("stop") or blocked is not False,"identity")
    flag(not known(title) or (target.get("name") and norm(target["name"]) not in norm(title)),"title")
    flag(not selected or not all(map(known,selected)) or norm(" ".join(selected))!=target["version"],"variant")
    flag("changed" in row,"changed_during_read")
    flag(region!=city,"city")
    flag(qty!="1","quantity")
    flag(no is not False or eta is not True,"stock_or_delivery")
    bound = not reasons
    value = price(prices[0]) if len(prices)==1 and re.fullmatch(r"[¥￥]\s*\d{1,9}(?:\.\d{1,2})?",prices[0]) else None
    flag(not value or panel.split()[:1]!=prices or len(panel)>=200,"price_panel")
    flag(bool(row.get("issue")), "incomplete")
    # Recognize a small safe grammar. Unknown promotion labels need review.
    main = re.sub(r"\s+", "", panel.partition("可再享")[0].strip()[len(prices[0]) if prices else 0:])
    if not re.fullmatch(r"(?:(?:单件价|京东价|售价)|"
                        r"到手价(?:[¥￥]\d+(?:\.\d{1,2})?)?已享受[：:]满1(?:件)?享[1-9](?:\.\d)?折)?", main):
        reasons.append("conditional")
    if not freight:
        reasons.append("freight_unknown")
    else:
        for f in freight:
            match = re.fullmatch(r"(?:满)?(\d+(?:\.\d+)?)元免(?:基础)?运费",f.strip())
            if not (f.strip() in ("免运费","包邮") or match and value and amount(value)>=amount(match[1])):
                reasons.append("freight_check")
                break
    return dict(sku=target["sku"],observed=row["at"],title=title,selected=selected,
                display_cny=value,panel=panel,freight=freight,city=region if region==city else None,
                flags=reasons,bound=bound,counts=row.get("counts",[]),end=row["end"])

def reconcile(cfg, captures, now):
    todo = plan(cfg)
    seen = defaultdict(list)
    pages, retry, latest, gaps = [], [], [], []
    rejected = 0
    covered = set()
    sampled = defaultdict(set)
    usable_tags = defaultdict(set)
    ttl = cfg.get("ttl_minutes",60)
    if type(ttl) is not int or ttl<1:
        raise ValueError("bad ttl")
    for batch in captures:
        if not isinstance(batch,dict) or not isinstance(batch.get("out"),list):
            rejected += 1
            continue
        for row in batch["out"]:
            if not isinstance(row,dict) or not isinstance(row.get("sku"),str) or row["sku"] not in todo:
                rejected += 1
                continue
            sku = row["sku"]
            target = todo[sku]
            try:
                rec = inspect(row,target,cfg["region"],now,ttl)
            except (TypeError,ValueError,KeyError,AttributeError,IndexError):
                rec = dict(sku=sku,flags=["missing_or_invalid"],bound=False)
            seen[sku].append(rec)
            if not rec["bound"] or row.get("issue"):
                continue
            key = "jd:"+sku
            url = "https://item.jd.com/"+sku+".html"
            cases = []
            raw = row.get("reviews")
            if not isinstance(raw,list):
                if target["reviews"] or row.get("counts") or row.get("n"):
                    gaps.append([sku,"reviews_omitted"])
                raw = []
            bad = 0
            for item in raw:
                if (not isinstance(item,list) or len(item)!=5 or not all(isinstance(x,str) for x in item[:4])
                    or not isinstance(item[4],list) or not item[4]
                    or any(k not in ("初始","当前商品","差评","中评","追评") for k in item[4])):
                    bad += 1
                    continue
                spec,date,body,follow,tags = item
                if norm(spec) != target["version"] or not isinstance(tags,list) or not tags:
                    continue
                if not re.fullmatch(r"(?:(?:\d{4}-)?\d{1,2}-\d{1,2}|今天|昨天|\d+[天小时分钟]+前)?",date):
                    date = ""
                if re.search(r"京豆|晒单返|积分奖励|有奖|返现|好评送|免费试用|默认评价了该商品.{0,3}$",body+follow):
                    continue
                if re.fullmatch(r"(?:购(?:买当天|后\d+天))?追评(?:还算可以|好|不错|满意|很好|一般|可以|非常好)[。！!]*",follow):
                    follow=""
                # A follow-up is part of the same case. Without a native ID,
                # exact text links are only suspected duplicates.
                rid = json.dumps([spec,date,body],ensure_ascii=False) if body else ""
                r = review(body+("，"+follow if follow else ""),key,rid,date,spec)
                if r:
                    usable_tags[sku].update(tags)
                    r["capture_tags"] = sorted(set(tags))
                    r["truncated"] |= max(len(body),len(follow))>=240
                    cases.append(r)
            if bad:
                gaps.append([sku,"invalid_review",bad])
            if cases:
                covered.add(sku)
            counts = row.get("counts")
            for c in counts if isinstance(counts,list) else []:
                if (isinstance(c,list) and len(c)==5 and c[0] in ("差评","追评","中评")
                    and c[0]==c[1] and type(c[4]) is int and c[4]>0):
                    sampled[sku].add(c[0])
            pages.append(dict(ids=[sku],url=url,observed=row["end"],path="visible",status="visible",
                              products=[dict(key=key,name=rec["title"],url=url)],
                              reviews=cases,raw_reviews=len(raw)))
    for sku,t in todo.items():
        if t["reviews"] and sku not in covered:
            gaps.append([sku,"no_usable_sample"])
        for tag in ("差评","追评","中评"):
            if tag in t["reviews"] and tag not in sampled[sku]:
                gaps.append([sku,"no_matching_window",tag])
            elif tag in t["reviews"] and tag not in usable_tags[sku]:
                gaps.append([sku,"no_usable_tag",tag])
        valid = [v for v in seen[sku] if v.get("observed")]
        valid.sort(key=lambda v:time_at(v["observed"]))
        if not valid or len(valid)!=len(seen[sku]):
            rec = dict(sku=sku,flags=["incomplete" if seen[sku] else "missing"],bound=False)
        else:
            rec = dict(valid[-1],flags=valid[-1]["flags"].copy())
            same = [v for v in valid if time_at(v["observed"])==time_at(rec["observed"])]
            if any(any(v.get(k)!=rec.get(k) for k in ("title","selected","display_cny","flags","panel","freight","city")) for v in same):
                rec["flags"].append("conflict")
            if rec["bound"] and rec.get("display_cny"):
                value = amount(rec["display_cny"])
                prev = next((v["display_cny"] for v in reversed(valid) if v["bound"] and v.get("display_cny")
                             and time_at(v["observed"])<time_at(rec["observed"])),t.get("previous"))
                if prev is not None and amount(prev)>0:
                    old = amount(prev)
                    rec["delta_cny"] = str(value-old)
                    limit = t.get("threshold")
                    if abs(value-old)>=old*Decimal("0.15") or (limit is not None and (old<=amount(limit))!=(value<=amount(limit))):
                        rec["flags"].append("recheck_price")
        rec["state"]="hold" if rec["flags"] else "display_only"
        latest.append(rec)
        if "stock_or_delivery" not in rec["flags"] and any(f in rec["flags"] for f in ("recheck_price","changed_during_read","conflict","time","missing","price_panel")):
            retry.append([sku,t["version"],""])
    leads = combine(pages)
    leads.update(latest=latest,history=dict(seen),recheck=retry,as_of=now.isoformat(),
                 review_gaps=gaps,rejected_inputs=rejected)
    return leads

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("plan",type=Path)
    ap.add_argument("captures",type=Path,nargs="*")
    ap.add_argument("-o",type=Path)
    ap.add_argument("--as-of")
    args=ap.parse_args()
    def load(p):
        return json.loads(p.read_text(encoding="utf-8-sig"))
    cfg=load(args.plan)
    if not args.captures:
        print(json.dumps(queue(plan(cfg).values()),ensure_ascii=False))
        return
    if not args.o:
        ap.error("use -o with a new file")
    result=reconcile(cfg,[load(p) for p in args.captures],
                     time_at(args.as_of) if args.as_of else datetime.now(timezone.utc))
    result["replay"]=bool(args.as_of)
    with args.o.open("x",encoding="utf8") as f:
        json.dump(result,f,ensure_ascii=False,indent=1)
    print(json.dumps([result["stats"],[[r["sku"],r.get("display_cny"),r["flags"]] for r in result["latest"]],result["recheck"],result["review_gaps"],result["rejected_inputs"]],ensure_ascii=False))

if __name__=="__main__":
    main()
