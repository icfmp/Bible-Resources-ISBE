#!/usr/bin/env python3
"""Extend retained navigation with heading-local receipts; preserve earlier pins."""
import argparse
from collections import Counter
import json
from pathlib import Path

from scripts.consolidate_isbe_locators import (
    OUTPUT as BASE, consolidate, crosses_gap, materialize, page_refs, receipts,
    pinned_ledger_prefix,
)
from scripts.index_isbe_page_navigation import build as physical, require
from scripts.isbe_heading_local_review import OUTPUT as LOCAL, verify_navigation
from scripts.isbe_pdf_witness import GAP, save
from scripts.validate_translation_identity import sha256
from scripts.validate_isbe_documentary_pages import LEDGER

OUTPUT=Path("witnesses/print/article-navigation-v2.json")

def apply_candidate(row,c,nav,proof):
    require(row["candidate_method"] is None and row["candidate_interval"] is None,
            "Cannot overwrite earlier candidate")
    v=row["volume"]
    pair=[c["first_page"],c["last_page"]]
    require(not row["baseline_gap_guard"] and not crosses_gap(v,pair,GAP),
            "Gap-guarded article")
    require(tuple(pair) in proof and proof[tuple(pair)]==c["extract_sha256"],
            "Missing verified extract receipt")
    row["candidate_method"]="heading_local"
    row["candidate_interval"]=pair
    row["candidate_pages"]=page_refs(nav,v,pair)
    row["heading_only_or_gap_hint"]=[]
    row["observed_outside_candidate"]=any(not pair[0]<=p<=pair[1] for p in row["observed_pages"])

def build(root):
    retained=json.loads((root/BASE).read_text())
    current_ledger=(root/LEDGER).read_bytes()
    historical=pinned_ledger_prefix(current_ledger,retained["visual_ledger_sha256"])
    # Replay the exact old index before adding current observations. The
    # heading-local report remains pinned to the immutable retained index.
    verify_navigation(consolidate(root,historical),retained)
    idx=consolidate(root,current_ledger)
    nav=physical(root)
    report=json.loads((root/LOCAL).read_text())
    require(report["navigation_sha256"]==sha256(root/BASE) and
            report["publication_permitted"] is False,"Heading-local pin drift")
    require(set(report["volumes"])==set(nav["volumes"]),"Volume coverage drift")
    proof={}
    for v,w in nav["volumes"].items():
        r=report["volumes"][v]
        require(r["source_pdf_sha256"]==w["original_sha256"] and
                r["navigation_sha256"]==report["navigation_sha256"],"Witness pin drift")
        proof[v]=receipts(report,v)
    wanted={r["article_id"]:r for r in idx["unresolved_worklist"] if r["heading_hint_pages"]}
    seen=set()
    additions=0
    partial={}
    for r in report["articles"]:
        i=r["article_id"]
        old=wanted[i]
        row=idx["articles"][i]
        require(i not in seen and r["source_key"]==old["source_key"] and
                r["volume"]==old["volume"] and r["heading_hint_pages"]==old["heading_hint_pages"] and
                not any(r[k] for k in ("visual_boundary_verified","documentary_clean_verified",
                                       "review_context_is_complete_article")),"Invalid hint row")
        seen.add(i)
        row["pass_statuses"]["heading_local"]=r["status"]
        if r["candidate"]:
            apply_candidate(row,r["candidate"],nav,proof[r["volume"]])
            additions+=1
        else:
            partial[i]=r["review_context_ranges"]
            for pair in partial[i]:
                require(not crosses_gap(r["volume"],pair,GAP),"Partial context crosses gap")
                page_refs(nav,r["volume"],pair)
    require(seen==set(wanted) and additions==report["new_candidate_intervals"],"Heading-local inventory drift")
    reverse={v:{p:[] for p in w["pages"]} for v,w in nav["volumes"].items()}
    counts=Counter()
    worklist=[]
    for i,r in idx["articles"].items():
        counts[r["candidate_method"] or "unresolved"]+=1
        for p in r["candidate_pages"]:
            reverse[r["volume"]][str(p["page"])].append(i)
        if not r["candidate_method"]:
            worklist.append({"article_id":i,"source_key":r["source_key"],"volume":r["volume"],
                             "heading_hint_pages":[p["page"] for p in r["heading_only_or_gap_hint"]],
                             "partial_review_ranges":partial.get(i,[]),
                             "pass_statuses":r["pass_statuses"],
                             "observed_boundary_status":r["observed_boundary_status"]})
    require(sum(len(x) for v in reverse.values() for x in v.values())==
            sum(len(r["candidate_pages"]) for r in idx["articles"].values()),"Reverse links differ")
    require(len(worklist)==report["remaining_total"] and
            len(partial)==report["remaining_hinted"],"Residual inventory drift")
    idx["schema"]=2
    idx["input_sha256"]["heading_local"]=sha256(root/LOCAL)
    idx["previous_navigation_sha256"]=sha256(root/BASE)
    idx["page_candidates"]=reverse
    idx["unresolved_worklist"]=worklist
    idx["summary"].update(candidate_coverage=dict(counts),
        candidate_intervals=len(idx["articles"])-counts["unresolved"],
        unresolved_with_heading_hint=sum(bool(r["heading_hint_pages"]) for r in worklist),
        unresolved_without_heading_hint=sum(not r["heading_hint_pages"] for r in worklist),
        physical_pages_without_complete_candidate=sum(not x for v in reverse.values() for x in v.values()),
        observed_outside_candidate=sum(r["observed_outside_candidate"] for r in idx["articles"].values()))
    return idx

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,default=Path("."))
    p.add_argument("--output",type=Path,default=OUTPUT)
    p.add_argument("--extract")
    a=p.parse_args()
    idx=build(a.root)
    if a.extract:
        print(json.dumps(materialize(a.root,idx,a.extract,a.output)))
    else:
        save(a.output,idx)
        print(json.dumps(idx["summary"]))

if __name__=="__main__":
    main()
