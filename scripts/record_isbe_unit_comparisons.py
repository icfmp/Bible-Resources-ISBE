"""Two-pass documentary review for restored entries and independent print units."""
from __future__ import annotations

import json
from collections import Counter

from scripts.prepare_isbe_clean_correction import digest, nonempty, require
from scripts.prepare_isbe_independent_units import active_regions, evidence_refs, plan_unit
from scripts.record_isbe_documentary_comparisons import CHECKS, versions
from scripts.select_translation_pilot import SOURCE_SHA256
from scripts.stage_isbe_correction_revisions import json_line

LEDGER = "editorial/documentary/unit-comparisons.jsonl"
HEADER = {"schema":1,"kind":"documentary_independent_unit_comparisons",
          "baseline_source_sha256":SOURCE_SHA256}


def encode(events):
    return "".join(json_line(x)+"\n" for x in [HEADER,*events])


def decode(raw):
    require(isinstance(raw,str) and bool(raw),"Missing unit comparison ledger")
    header,*events=[json.loads(line) for line in raw.splitlines()]
    require(header==HEADER and raw==encode(events),"Invalid unit comparison ledger")
    return events


def version(event, article_history, correction_id=None):
    value={"unit_event_sha256":digest(json_line(event)),"article_version":None}
    if event["disposition"]=="existing_article":
        history=article_history[event["article_id"]]
        require(correction_id in history,"Unknown matched article version")
        value["article_version"]=history[correction_id]
    else:
        require(correction_id is None,"Independent unit has no canonical correction ID")
    return value


def evaluate(context, units, corrections, comparisons):
    nav,obs=context["nav"],context["observations"]
    history=versions(context,corrections)
    current_report,current_regions=active_regions(nav,obs)
    snapshots={len(obs):(current_report,current_regions)}
    known={e["event_id"]:e for e in units}
    require(len(known)==len(units),"Duplicate unit event")
    current={e["unit_id"]:e for e in units}
    active,seen={},set()
    for e in comparisons:
        uid,eid=e["unit_id"],e["event_id"]
        unit=known.get(e["unit_event_id"])
        require(unit is not None and unit["unit_id"]==uid and nonempty(eid) and eid not in seen and
                e["supersedes"]==(active[uid]["event_id"] if uid in active else None),
                "Unknown unit comparison or broken revision chain")
        require(nonempty(e["reviewer"]) and nonempty(e["notes"]),"Explicit reviewer and notes required")
        require(e["version"]==version(unit,history,e["correction_id"]),"Unit comparison revision mismatch")
        count=e["observation_count"]
        require(type(count) is int and 0<count<=len(obs) and
                e["observation_prefix_sha256"]==digest("".join(json_line(r)+"\n" for r in obs[:count])),
                "Unit comparison observation snapshot mismatch")
        if count not in snapshots:
            snapshots[count]=active_regions(nav,obs[:count])
        report,regions=snapshots[count]
        require(uid in regions and e["evidence"]==evidence_refs(regions[uid])==unit["evidence"],
                "Unit comparison must bind all active regions of exact unit revision")
        state=plan_unit(unit,report,regions,context["articles"])
        checks=e["checks"]
        require(isinstance(checks,dict) and set(checks)==set(CHECKS) and
                all(isinstance(v,dict) and v.get("status") in ("matches","not_present","unresolved","not_checked")
                    and nonempty(v.get("notes")) for v in checks.values()),"Incomplete unit comparison checklist")
        issues=e["unresolved"]
        require(isinstance(issues,list) and all(nonempty(x) for x in issues),"Invalid unresolved unit issues")
        outcome=e["outcome"]
        require(outcome in ("partial","unresolved","compared","independently_validated"),"Unknown unit comparison outcome")
        if outcome in ("compared","independently_validated"):
            require(state["disposition"]!="unresolved" and
                    report["units"][uid]["boundary_status"]=="complete_observed" and not issues and
                    all(v["status"] in ("matches","not_present") for v in checks.values()) and
                    checks["boundaries"]["status"]=="matches" and checks["structure"]["status"]=="matches",
                    "Incomplete or unresolved independent unit cannot pass")
            if state["disposition"] in ("existing_article","restore_article"):
                require(checks["prose"]["status"]=="matches","Article prose comparison required")
        if outcome=="unresolved":
            require(bool(issues),"Unresolved unit needs explicit issues")
        prior=active.get(uid)
        if outcome=="independently_validated":
            require(prior is not None and prior["outcome"]=="compared" and
                    prior["reviewer"].strip().casefold()!=e["reviewer"].strip().casefold() and
                    all(prior[k]==e[k] for k in ("unit_event_id","version","correction_id","evidence")),
                    "Independent unit review needs matching first pass by distinct reviewer")
        if prior:
            require(count>=prior["observation_count"],"Unit comparison observation history regressed")
        active[uid]=e
        seen.add(eid)
    rows=[]
    for uid in sorted(set(current_regions)|set(current)):
        unit=current.get(uid)
        e=active.get(uid)
        status="unread"
        if e:
            cid=None
            if unit and unit["disposition"]=="existing_article":
                cid=next(reversed(history[unit["article_id"]]))
            refs=evidence_refs(current_regions.get(uid,[]))
            fresh=bool(unit and e["unit_event_id"]==unit["event_id"] and
                e["version"]==version(unit,history,cid) and e["correction_id"]==cid and
                e["evidence"]==refs==unit["evidence"])
            if fresh and unit["disposition"]=="existing_article":
                correction_ids=set(history[unit["article_id"]])-{None}
                fresh=not correction_ids.intersection(context.get("stale_article_corrections",[]))
            status=e["outcome"] if fresh else "stale"
        rows.append({"unit_id":uid,"status":status,"event_id":e["event_id"] if e else None,
                     "disposition":unit["disposition"] if unit else "unresolved"})
    return {"units":rows,"counts":dict(Counter(r["status"] for r in rows)),
            "historical_fidelity_machine_certified":False,"publication_permitted":False}
