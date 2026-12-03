#!/usr/bin/env python3
"""Durable two-pass comparison records; technical checks never infer fidelity."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from scripts.prepare_isbe_clean_correction import digest, nonempty, require
from scripts.prepare_isbe_independent_units import evidence_refs
from scripts.select_translation_pilot import SOURCE_SHA256, stable_xml_fingerprint
from scripts.stage_isbe_correction_revisions import json_line, parse_ledger
from scripts.validate_isbe_documentary_pages import summarize
from scripts.verify_isbe_correction_repository import read_text

LEDGER = "editorial/documentary/comparisons.jsonl"
HEADER = {"schema":1,"kind":"documentary_article_comparisons","baseline_source_sha256":SOURCE_SHA256}
CHECKS = ("boundaries","prose","headings","punctuation","original_scripts",
          "references","notes","tables_illustrations","structure")


def encode(events):
    return "".join(json_line(x)+"\n" for x in [HEADER,*events])


def decode(raw):
    require(isinstance(raw,str) and bool(raw),"Missing comparison ledger")
    header,*events=[json.loads(line) for line in raw.splitlines()]
    require(header==HEADER and raw==encode(events),"Invalid comparison ledger")
    return events


def versions(context, corrections):
    """Known baseline and revision pins; no arbitrary source/target version."""
    history={}
    for ident,article in context["articles"].items():
        p=context["inventory"][ident]
        history[ident]={None:{"source_article_sha256":stable_xml_fingerprint(article),
                              "source_markdown_sha256":p["source_markdown_sha256"],
                              "french_markdown_sha256":p["target_markdown_sha256"]}}
    for event in corrections:
        r=event["receipt"]
        history[r["article_id"]][r["correction_id"]]={
            "source_article_sha256":r["source_article_sha256_after"],
            "source_markdown_sha256":r["source_markdown_sha256_after"],
            "french_markdown_sha256":r["french_markdown_sha256_after"]}
    return history


def evidence_snapshot(nav, observations):
    report=summarize(nav,observations)
    latest={(r["volume"],r["page"]):r for r in observations}
    regions=defaultdict(list)
    for _,row in sorted(latest.items()):
        for i,region in enumerate(row["regions"]):
            if region["kind"]=="article":
                regions[region["unit_id"]].append((row,i,region))
    return report, {ident:evidence_refs(rs) for ident,rs in regions.items()}


def evaluate(context, events, corrections=None):
    """Replay comparisons, then derive current statuses against live pins.

    A recorded independent validation is an explicit human/editorial
    attestation, not a result of compilation or this machine check.
    """
    if corrections is None:
        corrections=parse_ledger(context["ledger"])
    nav,obs=context["nav"],context["observations"]
    history=versions(context,corrections)
    current_report,current_refs=evidence_snapshot(nav,obs)
    snapshots={len(obs):(current_report,current_refs)}
    active,seen={},set()
    for e in events:
        ident,eid=e["article_id"],e["event_id"]
        require(ident in history and nonempty(eid) and eid not in seen and
                e["supersedes"]==(active[ident]["event_id"] if ident in active else None),
                "Unknown article or broken comparison revision chain")
        require(nonempty(e["reviewer"]) and nonempty(e["notes"]),"Explicit reviewer and comparison notes required")
        cid=e["correction_id"]
        require(cid in history[ident] and e["version"]==history[ident][cid],
                "Unknown or altered manuscript revision")
        count=e["observation_count"]
        require(type(count) is int and 0<count<=len(obs) and
                e["observation_prefix_sha256"]==digest("".join(json_line(r)+"\n" for r in obs[:count])),
                "Comparison observation snapshot mismatch")
        if count not in snapshots:
            snapshots[count]=evidence_snapshot(nav,obs[:count])
        report,refs=snapshots[count]
        require(bool(refs.get(ident)) and e["evidence"]==refs[ident],
                "Comparison requires every active observed article region")
        checks=e["checks"]
        require(isinstance(checks,dict) and set(checks)==set(CHECKS) and
                all(isinstance(v,dict) and v.get("status") in ("matches","not_present","unresolved","not_checked")
                    and nonempty(v.get("notes")) for v in checks.values()),"Incomplete comparison checklist")
        issues=e["unresolved"]
        require(isinstance(issues,list) and all(nonempty(x) for x in issues),"Invalid unresolved issue list")
        outcome=e["outcome"]
        require(outcome in ("partial","unresolved","compared","independently_validated"),
                "Unknown comparison outcome")
        complete=report["units"][ident]["boundary_status"]=="complete_observed"
        if outcome in ("compared","independently_validated"):
            require(complete and not issues and all(v["status"] in ("matches","not_present")
                    for v in checks.values()) and checks["boundaries"]["status"]=="matches" and
                    checks["prose"]["status"]=="matches","Unresolved or incomplete comparison cannot pass")
        if outcome=="unresolved":
            require(bool(issues),"Unresolved outcome requires explicit issues")
        if outcome=="independently_validated":
            prior=active.get(ident)
            require(prior is not None and prior["outcome"]=="compared" and
                    prior["reviewer"].strip().casefold()!=e["reviewer"].strip().casefold() and
                    prior["version"]==e["version"] and prior["correction_id"]==cid and
                    prior["evidence"]==e["evidence"],
                    "Independent review must follow a distinct matching first pass")
        if ident in active:
            require(count>=active[ident]["observation_count"],"Comparison observation history regressed")
        active[ident]=e
        seen.add(eid)
    rows=[]
    for ident,known in history.items():
        current_id=next(reversed(known))
        e=active.get(ident)
        stale=bool(e and (e["correction_id"]!=current_id or
                e["version"]!=known[current_id] or e["evidence"]!=current_refs.get(ident)))
        status="stale" if stale else e["outcome"] if e else "unread"
        if status=="independently_validated" and context.get("stale_article_corrections"):
            # Only block the affected article, not the entire corpus report.
            ids={x["receipt"]["correction_id"] for x in corrections if x["receipt"]["article_id"]==ident}
            if ids.intersection(context["stale_article_corrections"]):
                status="stale"
        rows.append({"article_id":ident,"status":status,"correction_id":current_id,
                     "event_id":e["event_id"] if e else None,
                     "boundary_status":current_report["units"].get(ident,{}).get("boundary_status","not_observed"),
                     "existing_french_draft":known[current_id]["french_markdown_sha256"] is not None,
                     "unresolved":e["unresolved"] if e else []})
    counts=Counter(r["status"] for r in rows)
    return {"articles":rows,"counts":dict(counts),"article_count":len(rows),
            "recorded_independent_validations":counts["independently_validated"],
            "historical_fidelity_machine_certified":False,"publication_permitted":False}


def prepare_comparison_delta(context, proposals, corrections=None):
    """Stage only current-version attestations. No automatic editorial claim."""
    prior=decode(read_text(context["root"],LEDGER))
    require(bool(proposals),"Empty comparison cohort")
    events=prior+list(proposals)
    result=evaluate(context,events,corrections)
    by_id={r["article_id"]:r for r in result["articles"]}
    require(all(e["observation_count"]==len(context["observations"]) for e in proposals),
            "New comparison must use current observation snapshot")
    require(all(by_id[e["article_id"]]["status"]!="stale" for e in proposals),
            "New comparison evidence or manuscript revision is stale")
    return {LEDGER:encode(events)},result


def main():
    from scripts.integrate_isbe_candidate import verify_complete_repository
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path("."))
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    context=verify_complete_repository(args.root)
    result=evaluate(context,decode(read_text(args.root,LEDGER)))
    with args.output.open("x",encoding="utf-8") as out:
        json.dump(result,out,ensure_ascii=False,indent=2)
        out.write("\n")
    print(json.dumps({k:v for k,v in result.items() if k!="articles"}))


if __name__=="__main__":
    main()
