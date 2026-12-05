#!/usr/bin/env python3
"""Consolidate all four research locator passes, without changing source ledgers.

Full-page PDFs are materialized on demand from the pinned original. A
candidate interval is not a verified editorial boundary. Observed boundaries
and OCR evidence are exposed separately, not silently merged into approvals.
"""
import argparse
import hashlib
from collections import Counter
import json
from pathlib import Path
import re

import pymupdf

from scripts.index_isbe_page_navigation import build as page_navigation, require
from scripts.isbe_pdf_witness import GAP, copy_and_verify, pinned, save, volume_witness
from scripts.validate_isbe_documentary_pages import LEDGER, load_ledger
from scripts.validate_translation_identity import sha256

PRINT = Path("witnesses/print")
INPUTS = {
    "heading_index": PRINT/"index.json",
    "prose_anchor": PRINT/"prose-anchor-candidates.json",
    "structural_anchor": PRINT/"structural-anchor-candidates.json",
    "residual_anchor": PRINT/"residual-anchor-candidates.json",
}
OUTPUT = PRINT/"article-navigation.json"

def interval(c):
    return [c["first_page"],c["last_page"]] if c else None

def crosses_gap(v,pair,gap):
    return bool(pair and gap and v==gap["volume"] and
                pair[0]<=gap["before_pdf_page"] and pair[1]>=gap["after_pdf_page"])

def select(old,prose,structural,residual):
    if (old.get("extract") or {}).get("whole_article_candidate"):
        return "heading_index",old["extract"]
    if "extract_sha256" in (prose.get("candidate") or {}):
        return "prose_anchor",prose["candidate"]
    if structural.get("candidate"):
        return "structural_anchor",structural["candidate"]
    if residual.get("candidate"):
        return "residual_anchor",residual["candidate"]
    return None,None

def page_refs(nav,v,pair):
    if pair is None:
        return []
    a,b=pair
    require(type(a) is int and type(b) is int and
            1<=a<=b<=len(nav["volumes"][v]["pages"]),"Invalid interval")
    return [{"page":p,**nav["volumes"][v]["pages"][str(p)]["locator"]}
            for p in range(a,b+1)]

def report_rows(report,ids,method):
    rows={r["article_id"]:r for r in report["articles"]}
    require(len(rows)==len(report["articles"])==len(ids) and
            set(rows)=={i for i,k in ids},"Missing/duplicate "+method+" identity")
    for ident,key in ids:
        r=rows[ident]
        require(r["source_key"]==key and not r["visual_boundary_verified"]
                and not r["documentary_clean_verified"],"Identity/approval drift")
    return rows

def receipts(report,v):
    rows=report["volumes"][v]["verified_research_extracts"]
    result={(r["first_page"],r["last_page"]):r["sha256"] for r in rows}
    require(len(result)==len(rows),"Duplicate extract receipt")
    return result

def pinned_ledger_prefix(data, expected_sha256):
    """Find the exact retained JSONL snapshot in the append-only ledger.

    Hash original bytes, including line endings; reject rewrites and partial
    records rather than silently accepting a newer observation state.
    """
    digest = hashlib.sha256()
    offset = 0
    for line in data.splitlines(keepends=True):
        digest.update(line)
        offset += len(line)
        if digest.hexdigest() == expected_sha256:
            return data[:offset]
    raise ValueError("Retained visual ledger is not an exact prefix of current ledger")


def consolidate(root, ledger_bytes=None):
    ids,manifest=pinned(root)
    nav=page_navigation(root)
    if ledger_bytes is None:
        ledger_bytes=(root/LEDGER).read_bytes()
    obs=load_ledger(root, ledger_bytes)
    pins={m:sha256(root/p) for m,p in INPUTS.items()}
    reports={m:json.loads((root/p).read_text()) for m,p in INPUTS.items()}
    require(all(r["publication_permitted"] is False for r in reports.values()),
            "Unexpected publication flag")
    for m in ("prose_anchor","structural_anchor","residual_anchor"):
        require(reports[m]["baseline_index_sha256"]==pins["heading_index"],"Baseline pin drift")
        for v in nav["volumes"]:
            require(reports[m]["volumes"][v]["source_pdf_sha256"]==
                    nav["volumes"][v]["original_sha256"],"Witness pin drift")
    require(reports["structural_anchor"]["prose_report_sha256"]==pins["prose_anchor"]
            and reports["residual_anchor"]["structural_report_sha256"]==pins["structural_anchor"],
            "Pass dependency pin drift")
    rows={m:report_rows(r,ids,m) for m,r in reports.items()}
    proof={(m,v):receipts(reports[m],v) for m in INPUTS if m!="heading_index"
           for v in nav["volumes"]}
    result={}
    counts=Counter()
    reverse={v:{p:[] for p in d["pages"]} for v,d in nav["volumes"].items()}
    review_counts=Counter()
    for ident,key in ids:
        old,prose,structural,residual=[rows[m][ident] for m in INPUTS]
        v=old["volume"]
        require(all(r["volume"]==v for r in (prose,structural,residual)),"Volume drift")
        prior1,c1=select(old,prose,{}, {})
        prior2,c2=select(old,prose,structural,{})
        require(structural["prior_method"]==prior1 and residual["prior_method"]==prior2,
                "Non-disjoint pass evidence")
        require(not (prior1 and structural["candidate"]) and not (prior2 and residual["candidate"]),
                "Duplicate later interval")
        m,c=select(old,prose,structural,residual)
        pair=interval(c)
        require(not crosses_gap(v,pair,GAP),"Accepted interval crosses scan gap")
        if m and m!="heading_index":
            require(proof[m,v].get(tuple(pair))==c["extract_sha256"],
                    "Missing matching verified extraction receipt")
        counts[m or "unresolved"]+=1
        candidate_pages=page_refs(nav,v,pair)
        for p in candidate_pages:
            reverse[v][str(p["page"])].append(ident)
        observed=obs["units"].get(ident)
        observed_pages=[p for vol,p in observed["pages"]] if observed else []
        if observed:
            require(observed["kind"]=="article" and all(vol==v for vol,p in observed["pages"]),
                    "Observation identity conflict")
        complete=bool(observed and observed["boundary_status"]=="complete_observed")
        conflict=bool(pair and observed_pages and
                      any(not pair[0]<=p<=pair[1] for p in observed_pages))
        # A complete observation is separate from the machine coverage metric.
        review_counts["observed_complete"]+=complete
        review_counts["observed_outside_candidate"]+=conflict
        hint=old.get("extract")
        hint_pair=interval(hint) if not pair else None
        row={"source_key":key,"volume":v,"candidate_method":m,"candidate_interval":pair,
             "candidate_pages":candidate_pages,
             "heading_only_or_gap_hint":page_refs(nav,v,hint_pair),
             "baseline_gap_guard":old.get("known_scan_gap_near_extract",False),
             "pass_statuses":{method:rows[method][ident]["status"] for method in INPUTS},
             "observed_boundary_status":observed["boundary_status"] if observed else "not_observed",
             "observed_pages":observed_pages,"observed_outside_candidate":conflict,
             "documentary_clean_verified":False}
        result[ident]=row
    require(dict(counts)==reports["residual_anchor"]["coverage"],"Coverage total differs")
    require(sum(len(x) for v in reverse.values() for x in v.values())==
            sum(len(r["candidate_pages"]) for r in result.values()),"Reverse links differ")
    # Retain no inferred bounds for unresolved entries. Prioritized clues
    # are explicit and cannot be passed to the complete-range extractor.
    worklist=[{"article_id":i,"source_key":r["source_key"],"volume":r["volume"],
               "observed_boundary_status":r["observed_boundary_status"],
               "heading_hint_pages":[p["page"] for p in r["heading_only_or_gap_hint"]],
               "pass_statuses":r["pass_statuses"]}
              for i,r in result.items() if not r["candidate_method"]]
    summary={"article_count":len(result),"physical_pages":nav["summary"]["physical_pages"],
             "candidate_coverage":dict(counts),"candidate_intervals":len(result)-counts["unresolved"],
             "unresolved_with_heading_hint":sum(bool(r["heading_hint_pages"]) for r in worklist),
             "unresolved_without_heading_hint":sum(not r["heading_hint_pages"] for r in worklist),
             "physical_pages_without_complete_candidate":sum(not x for v in reverse.values() for x in v.values()),
             "observed_complete_articles":review_counts["observed_complete"],
             "observed_outside_candidate":review_counts["observed_outside_candidate"],
             "observed_non_article_units":sum(u["kind"]!="article" for u in obs["units"].values()),
             "documentary_clean_approvals_claimed":0}
    return {"schema":1,"scope":"Research locators, not documentary approval",
            "source_sha256":nav["source_sha256"],"input_sha256":pins,
            "page_receipt_sha256":nav["input_page_receipt_sha256"],
            "visual_ledger_sha256":hashlib.sha256(ledger_bytes).hexdigest(),"known_scan_gap":GAP,
            "summary":summary,"articles":result,"page_candidates":reverse,
            "unresolved_worklist":worklist,
            "observed_non_article_units":{i:u for i,u in obs["units"].items() if u["kind"]!="article"},
            "publication_permitted":False}

def materialize(root,index,unit,out):
    require(re.fullmatch(r"[a-zA-Z0-9._-]+",unit) is not None,"Invalid stable ID")
    row=index["articles"][unit]
    pair=row["candidate_interval"]
    require(pair is not None and row["candidate_method"] is not None,
            "No complete candidate; use heading hints/physical pages")
    v=row["volume"]
    require(not crosses_gap(v,pair,GAP),"Candidate crosses known witness gap")
    root,out=root.resolve(),out.resolve()
    require(not out.is_relative_to(root),"Research output must remain outside repository")
    _,manifest=pinned(root)
    pdf=root/PRINT/"original"/f"volume-{v}.pdf"
    witness=volume_witness(manifest,v,pdf)
    out.mkdir(parents=True,exist_ok=False)
    destination=out/(unit+".pdf")
    with pymupdf.open(pdf) as source:
        copy_and_verify(source,*pair,destination,{})
    receipt={"article_id":unit,"source_key":row["source_key"],"volume":v,
             "candidate_method":row["candidate_method"],"candidate_interval":pair,
             "original_pdf_sha256":witness["pdf_sha256"],"pdf_sha256":sha256(destination),
             "page_geometry_raster_text_verified":True,"visual_boundary_verified":False,
             "publication_permitted":False}
    save(out/"receipt.json",receipt)
    return receipt

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,default=Path("."))
    sub=p.add_subparsers(dest="command",required=True)
    b=sub.add_parser("build")
    b.add_argument("--output",type=Path,default=OUTPUT)
    s=sub.add_parser("sample")
    s.add_argument("--output",type=Path,required=True)
    e=sub.add_parser("extract")
    e.add_argument("--article",required=True)
    e.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    idx=consolidate(a.root)
    if a.command=="build":
        save(a.output,idx)
        print(json.dumps(idx["summary"]))
    elif a.command=="extract":
        print(json.dumps(materialize(a.root,idx,a.article,a.output)))
    else:
        # One real article per method/volume, whenever available.
        seen=set()
        records=[]
        for i,r in idx["articles"].items():
            key=(r["volume"],r["candidate_method"])
            if not key[1] or key in seen:
                continue
            seen.add(key)
            records.append(materialize(a.root,idx,i,a.output/i))
        print(json.dumps({"sample_extracts_verified":len(records),
                          "methods":sorted({r["candidate_method"] for r in records})}))
        save(a.output/"SAMPLE_RECEIPT.json",records)

if __name__=="__main__":
    main()
