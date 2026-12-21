"""Read one or more batch results offline. Emit a small evidence shortlist with source references."""
import argparse
import json
from pathlib import Path

def select(docs, keys, terms, limit):
    groups, selected, sources, reviews = {}, {}, {}, {}
    for i,d in enumerate(docs):
        if d["mode"]!="leads_only":
            raise ValueError("use batch results only")
        for g in d["products"]:
            key=g["key"]
            if keys and key not in keys:
                continue
            for o in g["observations"]:
                source=d["sources"][o["source"]]
                fields={k:v for k,v in o.get("parameters",{}).items()
                        if not terms or any(t in k.lower() or t in str(v).lower() for t in terms)}
                ref=str(i)+"/"+str(o["source"])
                row={k:o[k] for k in ("name","reference_cny","claims","feedback_url","ads") if k in o}
                row.update(fields=fields,ref=ref)
                if g.get("conflicts"):
                    row["conflicts"]=g["conflicts"]
                if g.get("claims_differ"):
                    row["claims_differ"]=True
                groups.setdefault(key,[]).append(row)
                sources[ref]=[source["url"],source.get("observed")]
        for r in d["reviews"]:
            relevant=[o for o in r["occurrences"] if not keys or o["key"] in keys]
            if not relevant:
                continue
            texts=list(dict.fromkeys(o.get("excerpt",r["excerpt"]) for o in relevant))
            if terms and not any(t in text.lower() for text in texts for t in terms):
                continue
            k=r["fingerprint"]
            case=reviews.setdefault(k,dict(keys=[],text=texts[0],refs=[],flags=r["flags"],
                                           shared=False,check_version=True))
            case["shared"] |= bool(r.get("multiple_listings"))
            if r.get("text_differs"):
                case["text_differs"]=True
            for o in relevant:
                if o["truncated"]:
                    case["truncated"]=True
                if o["key"] not in case["keys"]:
                    case["keys"].append(o["key"])
                ref=[str(i)+"/"+str(o["source"]),o["date"],o["variant_hint"]]
                text=o.get("excerpt",r["excerpt"])
                if text!=case["text"]:
                    ref.append(text)
                case["refs"].append(ref)
            if len(case["keys"])>1:
                case["shared"]=True
    # Never silently choose between differing references for one listing.
    for key,rows in groups.items():
        if not keys and terms and not any(t in str(rows).lower() for t in terms):
            continue
        selected[key]=rows
    ordered=sorted(reviews.values(),key=lambda c:(-len(c["flags"]), c["shared"]))
    p=dict(list(selected.items())[:limit])
    r=ordered[:limit]
    refs={o["ref"] for rows in p.values() for o in rows} | {ref[0] for c in r for ref in c["refs"]}
    return dict(mode="leads_only",listing_matches=len(selected),review_matches=len(ordered),
                listings=p,reviews=r,sources={k:v for k,v in sources.items() if k in refs},
                missing_keys=sorted(set(keys)-set(groups)))

if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("inputs",nargs="+",type=Path)
    ap.add_argument("--keys",nargs="+",default=[])
    ap.add_argument("--terms",nargs="+",default=[])
    ap.add_argument("--limit",type=int,default=8)
    a=ap.parse_args()
    if a.limit<1:
        ap.error("positive limit required")
    print(json.dumps(select([json.loads(p.read_text(encoding="utf-8-sig")) for p in a.inputs],
                            a.keys,[s.lower() for s in a.terms],a.limit),ensure_ascii=False))
