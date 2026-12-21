"""Review a proposed shortlist against fresh offer evidence. Offline, Python 3.10+."""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from audit import amount, audit, known, time_at, platform_key


def checked(data, now, replay=False):
    result = audit(data, now)
    status = {r["id"]:r for r in result["summary"]}
    targets = {r["id"]:r for r in data["targets"]}
    priorities = data["priorities"]
    if (not isinstance(priorities,list) or not priorities or not all(map(known,priorities))
            or len(set(priorities))!=len(priorities)):
        raise ValueError("provide ordered, distinct priorities")
    weights = data.get("weights")
    if weights is not None and (set(weights)!=set(priorities)
            or sum(amount(x) for x in weights.values())!=100):
        raise ValueError("explicit percentage weights must match priorities and sum to 100")
    order = data["ranking"]
    if not isinstance(order,list) or not order or len(set(order))!=len(order) or set(order)-targets.keys():
        raise ValueError("rank each known ID at most once")
    omitted = [k for k in targets if k not in order and status[k]["status"]!="exclude"
               and not known(targets[k].get("omit_reason"))]
    decisions = []
    seen = set()
    versions = set()
    for k in order:
        t, st = targets[k], status[k]
        errors = []
        identity = (tuple(sorted(t["spec"].items())),t["quantity"],t["pack_size"],t.get("unit"))
        if identity in versions:
            errors.append("duplicate_version")
        versions.add(identity)
        if result["ambiguous_skus"]:
            errors.append("resolve_sku_ownership")
        if st["status"]!="compare":
            errors.append(st["status"])
        if omitted:
            errors.append("unexplained_omissions")
        for field in ("reason","tradeoff","switch"):
            if not known(t.get(field)):
                errors.append("missing_"+field)
        for criterion in priorities + data["required"]:
            e = t.get("evidence",{}).get(criterion,{})
            if (not known(e.get("finding")) or not known(e.get("source"))
                    or e.get("kind") not in ("spec","test","experience","offer","inference")):
                errors.append("check:"+criterion)
            elif criterion in data["required"] and e["kind"]=="inference":
                errors.append("unproven:"+criterion)
        feedback = t.get("feedback",{})
        if feedback.get("state")=="supported":
            if (not all(known(feedback.get(f)) for f in ("source","version","finding"))
                    or feedback.get("same_variant") is not True or feedback.get("version")!=t["spec"]["version"]):
                errors.append("review_unverified")
        elif feedback.get("state")!="gap" or not known(feedback.get("reason")):
            errors.append("review_missing")
        elif t.get("needs_reviews") or any(e.get("kind")=="experience" for e in t.get("evidence",{}).values()):
            errors.append("review_gap")
        item = dict(id=k, issues=errors, feedback=feedback.get("state"))
        if st["status"]=="compare":
            index = st["lowest_row"]
            q = data["quotes"][index-1]
            signature = (platform_key(q["platform"]),q["sku"])
            if signature in seen:
                errors.append("duplicate_listing")
            seen.add(signature)
            item.update(row=index, total_cny=result["rows"][index-1]["observed_total"])
        decisions.append(item)
    # Never silently promote a different item if the proposed winner is blocked.
    ready = not replay and not any(d["issues"] for d in decisions)
    return dict(mode="replay" if replay else "review", as_of=now.isoformat(),
                ranking=decisions, unexplained_omissions=omitted,
                eligible_first=order[0] if ready else None,
                result="check_complete" if ready else "review_required",
                offer_audit=result)


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--as-of",help="replay only")
    a = p.parse_args()
    out = checked(json.loads(a.input.read_text(encoding="utf-8-sig")),
                  time_at(a.as_of) if a.as_of else datetime.now(timezone.utc), bool(a.as_of))
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(out,f,ensure_ascii=False,indent=2)
    print(json.dumps({k:v for k,v in out.items() if k!="offer_audit"},ensure_ascii=False))
