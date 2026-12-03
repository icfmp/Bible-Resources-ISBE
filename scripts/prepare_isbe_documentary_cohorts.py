#!/usr/bin/env python3
"""Page-first documentary work queue, plus independent canonical article coverage.

Cohorts are stable physical page ranges, not inferred article boundaries.
The progress report is a disposable view of the durable observation ledger.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path

from scripts.index_isbe_page_navigation import build, require
from scripts.prepare_isbe_clean_correction import digest
from scripts.stage_isbe_correction_revisions import json_line
from scripts.validate_isbe_documentary_pages import LEDGER, load_ledger, summarize


def build_queue(nav, observations, page_budget=20):
    require(type(page_budget) is int and page_budget>0,"Positive integer page budget required")
    report=summarize(nav,observations)
    latest={(r["volume"],r["page"]):r for r in observations}
    gap=nav["known_missing_printed_folios"]
    cohorts=[]
    page_owner={}
    for volume,witness in sorted(nav["volumes"].items(),key=lambda x:int(x[0])):
        pages=sorted(map(int,witness["pages"]))
        ranges=[]
        for p in pages:
            if (not ranges or len(ranges[-1])>=page_budget or
                    p!=ranges[-1][-1]+1 or
                    (gap and volume==gap["volume"] and p==gap["after_pdf_page"])):
                ranges.append([])
            ranges[-1].append(p)
        for group in ranges:
            cid=f"v{volume}-p{group[0]:04d}-{group[-1]:04d}"
            work=[]
            counts=Counter()
            for p in group:
                key=(volume,p)
                require(key not in page_owner,"Duplicate cohort page")
                page_owner[key]=cid
                page=witness["pages"][str(p)]
                obs=latest.get(key)
                status=obs["review_extent"] if obs else "unread"
                unresolved=bool(obs and any(r["kind"]=="unresolved" for r in obs["regions"]))
                counts[status]+=1
                counts["unresolved_pages"]+=unresolved
                work.append({"page":p,"locator":page["locator"],
                             "provisional_article_candidates":page["article_candidates"],
                             "observation_id":obs["observation_id"] if obs else None,
                             "visual_status":status,"unresolved_regions":unresolved,
                             "printed_folio":obs["printed_folio"] if obs else None})
            status=("whole_pages_observed" if counts["whole_page"]==len(group)
                    else "not_started" if counts["unread"]==len(group) else "in_progress")
            cohorts.append({"cohort_id":cid,"volume":volume,"original_sha256":witness["original_sha256"],
                            "first_page":group[0],"last_page":group[-1],"page_count":len(group),
                            "status":status,"counts":dict(counts),"pages":work})
    expected={(v,int(p)) for v,w in nav["volumes"].items() for p in w["pages"]}
    require(set(page_owner)==expected,"Incomplete physical page queue")
    articles=[]
    for ident,row in nav["articles"].items():
        found=report["units"].get(ident)
        observed_pages=found["pages"] if found else []
        candidate_cohorts=sorted({page_owner[(row["volume"],p)] for p in row["candidate_pages"]})
        observed_cohorts=sorted({page_owner[tuple(p)] for p in observed_pages})
        status=found["boundary_status"] if found else "not_observed"
        articles.append({"article_id":ident,"source_key":row["source_key"],"volume":row["volume"],
                         "provisional_status":row["status"],"candidate_cohorts":candidate_cohorts,
                         "observed_cohorts":observed_cohorts,"boundary_status":status,
                         "documentary_comparison_status":"not_certified_by_queue"})
    require(len(articles)==len(nav["articles"]),"Incomplete article queue")
    independent=[{"unit_id":i,**row} for i,row in sorted(report["units"].items())
                 if row["kind"]!="article"]
    return {"schema":1,"source_sha256":nav["source_sha256"],"page_budget":page_budget,
            "observation_prefix_sha256":digest("".join(json_line(r)+"\n" for r in observations)),
            "known_missing_printed_folios":gap,
            "cohorts":cohorts,"article_reconciliation":articles,"independent_units":independent,
            "summary":{"physical_pages":len(expected),"cohorts":len(cohorts),
                       "cohorts_whole_pages_observed":sum(c["status"]=="whole_pages_observed" for c in cohorts),
                       "pages_observed":report["pages_observed"],
                       "whole_pages_reviewed":report["whole_pages_reviewed"],
                       "partial_pages_reviewed":report["partial_pages_reviewed"],
                       "unread_pages":report["pages_not_observed"],
                       "articles":len(articles),
                       "article_boundary_status_counts":dict(Counter(a["boundary_status"] for a in articles)),
                       "independent_units_observed":len(independent),
                       "documentary_clean_approvals":0},
            "next_page_cohort":next((c["cohort_id"] for c in cohorts
                                     if c["status"]!="whole_pages_observed"),None),
            "publication_permitted":False}


def from_repository(root,page_budget=20):
    nav=build(root)
    load_ledger(root) # Validate exact ledger header and witness receipts first.
    _,*observations=[json.loads(line) for line in (root/LEDGER).read_text(encoding="utf-8").splitlines()]
    result=build_queue(nav,observations,page_budget)
    result["input_index_sha256"]=nav["input_index_sha256"]
    result["input_page_receipt_sha256"]=nav["input_page_receipt_sha256"]
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path("."))
    parser.add_argument("--page-budget",type=int,default=20)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    result=from_repository(args.root,args.page_budget)
    with args.output.open("x",encoding="utf-8") as out:
        json.dump(result,out,ensure_ascii=False,indent=2)
        out.write("\n")
    print(json.dumps(result["summary"]))


if __name__=="__main__":
    main()
