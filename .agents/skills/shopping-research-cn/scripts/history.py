"""Summarize previously saved, normalized quotes, grouped by like-for-like conditions."""
import argparse
from collections import defaultdict
from datetime import datetime,timezone
from pathlib import Path
import json
from audit import amount, audit, platform_key, time_at, non_live


def summarize(docs, now):
    groups = defaultdict(dict)
    collisions = defaultdict(set)
    skipped = 0
    for doc in docs:
        if non_live(doc) or "quotes" not in doc:
            skipped += 1
            continue
        targets = {t["id"]:t for t in doc["targets"]}
        for q in doc["quotes"]:
            try:
                at = time_at(q["observed"]).astimezone(timezone.utc)
                if at>now:
                    raise ValueError("future")
                t = targets[q["target"]]
                # Ignore current budget/fit, preserve identity and transaction conditions.
                snapshot = dict(doc,targets=[t],quotes=[q],max_cny=None)
                row = audit(snapshot,at)["rows"][0]
                if set(row["reasons"]) & {"wrong_variant","wrong_region","unbound_listing",
                         "not_selected","wrong_quantity","wrong_pack_size","wrong_unit","non_live_input"}:
                    raise ValueError("unbound observation")
                identity = [doc["region"],t["spec"],t["quantity"],t["pack_size"],t.get("unit"),
                            platform_key(q["platform"]),q["seller"],q["sku"],"public"]
                key = json.dumps(identity,ensure_ascii=False,sort_keys=True)
                group = groups[key]
                value = row["observed_total"] if not row["reasons"] and q["terms"]=="public" else None
                ts = at.isoformat()
                collisions[(identity[0],identity[5],identity[7],ts)].add(
                    json.dumps(t["spec"],sort_keys=True,ensure_ascii=False))
                group.setdefault(ts,set()).add(value)
            except (ValueError,KeyError,TypeError):
                skipped += 1
    result = []
    conflicts=0
    for key,g in groups.items():
        ident=json.loads(key)
        observations=[]
        local_conflicts=0
        for ts,values in sorted(g.items()):
            if len(values)>1 or len(collisions[(ident[0],ident[5],ident[7],ts)])>1:
                conflicts+=1
                local_conflicts+=1
            elif None in values:
                skipped+=1
            else:
                observations.append((ts,next(iter(values))))
        if observations:
            result.append(dict(identity=json.loads(key), samples=observations,
                               sample_low_cny=min((v for _,v in observations),key=amount),
                               conflicts=local_conflicts))
    return dict(mode="historical_observations_only",groups=result,skipped=skipped,conflicts=conflicts)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("inputs",nargs="+",type=Path)
    p.add_argument("-o",type=Path,required=True)
    a=p.parse_args()
    out=summarize([json.loads(x.read_text(encoding="utf-8-sig")) for x in a.inputs],
                  datetime.now(timezone.utc))
    with a.o.open("x",encoding="utf-8") as f:
        json.dump(out,f,ensure_ascii=False,indent=2)
    print(len(out["groups"]),"groups,",out["skipped"],"skipped")
