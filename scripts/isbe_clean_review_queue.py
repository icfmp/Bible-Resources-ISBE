#!/usr/bin/env python3
"""Prioritize documentary checks without turning OCR scores into approvals."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import tempfile
import xml.etree.ElementTree as ET

from scripts.audit_tei_structure import analyze
from scripts.index_isbe_page_navigation import require
from scripts.isbe_clean_ocr_triage import OUTPUT as TRIAGE, NAV
from scripts.isbe_pdf_witness import GAP, save
from scripts.consolidate_isbe_locators import crosses_gap
from scripts.integrate_isbe_candidate import verify_complete_repository, assemble_complete
from scripts.prepare_isbe_documentary_cohorts import build_queue
from scripts.record_isbe_documentary_comparisons import LEDGER, decode, evaluate
from scripts.verify_isbe_correction_repository import read_text
from scripts.validate_translation_identity import sha256, TEI, XML_ID

OUTPUT=Path("witnesses/print/clean-review-queue.json")
SAMPLE_PER_VOLUME=5
REVIEW_WORD_BUDGET=2500
SAMPLE_SEED="isbe-1915-exact-candidate-pilot-v1"


def sample_exact(rows, count=SAMPLE_PER_VOLUME):
    """Stable stratified sample; never choose by convenience or score."""
    groups=defaultdict(list)
    for r in rows:
        if r["bounded_comparison"]["status"]=="bounded_latin_exact_candidate":
            groups[r["volume"]].append(r)
    result=[]
    for v,group in sorted(groups.items()):
        selected=sorted(group,key=lambda r:hashlib.sha256(
            (SAMPLE_SEED+":"+r["article_id"]).encode()).hexdigest())[:count]
        result.extend(selected)
    return result


def review_rows(triage, navigation, documentary):
    articles=navigation["articles"]
    status={r["article_id"]:r for r in documentary["articles"]}
    rows=triage["articles"]
    require(len(rows)==len(articles)==len(status)==len({r["article_id"] for r in rows})
            and {r["article_id"] for r in rows}==set(articles)==set(status),
            "Review queue inventory mismatch")
    sampled={r["article_id"] for r in sample_exact(rows)}
    result=[]
    for r in rows:
        ident=r["article_id"]
        n=articles[ident]
        require((r["source_key"],r["volume"])==(n["source_key"],n["volume"]),
                "Review identity mismatch")
        b=r["bounded_comparison"]
        pair=r["candidate_interval"]
        require(pair==n["candidate_interval"] and not crosses_gap(r["volume"],pair,GAP),
                "Review interval drift")
        observed=r["observed_region_comparison"]
        reasons=[]
        if ident in sampled: reasons.append("exact_candidate_visual_sample")
        if b.get("script_count_difference"): reasons.append("script_count_difference")
        if b["status"]=="bounded_extent_unresolved": reasons.append("unresolved_extent")
        if b["status"]=="bounded_differences_detected": reasons.append("text_difference")
        if b["status"] in ("bounded_short_span_review","bounded_long_span_review"):
            reasons.append("length_requires_review")
        if observed and observed["status"]=="observed_region_text_incomplete":
            reasons.append("observed_region_text_incomplete")
        if observed and observed.get("comparison") and observed["comparison"].get("script_count_difference"):
            reasons.append("observed_script_count_difference")
        if b["status"]=="bounded_latin_exact_candidate" and ident not in sampled:
            reasons.append("exact_candidate_unverified")
        if n["observed_outside_candidate"]: reasons.append("observed_locator_conflict")
        if status[ident]["status"] in ("stale","unresolved","partial"):
            reasons.append("documentary_followup")
        pages=sorted(set(n["observed_pages"] or []) |
                     set(p["page"] for p in n["candidate_pages"]) |
                     set(p["page"] for p in n["heading_only_or_gap_hint"]))
        if b.get("first_line") and b.get("next_heading_line"):
            first,last=b["first_line"]["page"],b["next_heading_line"]["page"]
            require(first<=last and not crosses_gap(r["volume"],[first,last],GAP),
                    "Bounded OCR review crosses scan gap")
            pages=sorted(set(pages)|set(range(first,last+1)))
        result.append({"article_id":ident,"source_key":r["source_key"],"volume":r["volume"],
                       "source_markdown_sha256":r["source_markdown_sha256"],
                       "source_latin_words":r["source_words"],
                       "documentary_status":status[ident]["status"],
                       "bounded_status":b["status"],"reasons":reasons,
                       "research_pages":pages,"complete_observed_regions":observed is not None,
                       "publication_permitted":False})
    return result


def review_priority(row):
    reasons=set(row["reasons"])
    if "exact_candidate_visual_sample" in reasons:
        return 0
    if "documentary_followup" in reasons or "observed_locator_conflict" in reasons:
        return 1
    if reasons & {"script_count_difference","observed_script_count_difference",
                  "observed_region_text_incomplete"}:
        return 2
    if "unresolved_extent" in reasons:
        return 3
    if reasons & {"text_difference","length_requires_review"}:
        return 4
    return 5


def review_batches(rows, budget=REVIEW_WORD_BUDGET):
    """Bound workload without claiming comparison; isolate oversized articles."""
    require(type(budget) is int and budget>0,"Invalid word budget")
    pending=[r for r in rows if r["documentary_status"]!="independently_validated"]
    ordered=sorted(pending,key=lambda r:(review_priority(r),r["volume"],
                    r["research_pages"][0] if r["research_pages"] else 10**9,r["article_id"]))
    batches=[]
    for r in ordered:
        words=r["source_latin_words"]
        require(type(words) is int and words>=0,"Invalid Latin word count")
        cost=max(1,words)
        group=(review_priority(r),r["volume"])
        if (not batches or batches[-1]["group"]!=list(group)
                or batches[-1]["budget_units"]+cost>budget
                or len(batches[-1]["article_ids"])>=50):
            batches.append({"group":list(group),"article_ids":[],"source_latin_words":0,
                            "budget_units":0,"oversized_single_article":cost>budget})
        b=batches[-1]
        b["article_ids"].append(r["article_id"])
        b["source_latin_words"]+=words
        b["budget_units"]+=cost
    require(len(pending)==sum(len(b["article_ids"]) for b in batches),
            "Review batch inventory differs")
    for i,b in enumerate(batches,1):
        b["batch_id"]=f"review-{i:04d}"
    return batches


def build(root,output):
    ctx=verify_complete_repository(root)
    triage=json.loads((root/TRIAGE).read_text(encoding="utf-8"))
    navigation=json.loads((root/NAV).read_text(encoding="utf-8"))
    require(triage["navigation_sha256"]==sha256(root/NAV)
            and triage["publication_permitted"] is False
            and navigation["publication_permitted"] is False,"Screening pin drift")
    documentary=evaluate(ctx,decode(read_text(root,LEDGER)))
    rows=review_rows(triage,navigation,documentary)
    for r in rows:
        require(r["source_markdown_sha256"]==sha256(
            root/"editions/en/classic"/(r["article_id"]+".md")),"Stale screening manuscript")
    # Keep physical page coverage and printed-only units independent of the
    # digital article list; OCR cannot detect all omitted articles.
    page_queue=build_queue(ctx["nav"],ctx["observations"])
    xml=assemble_complete(ctx)
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/"candidate.xml"
        ET.ElementTree(xml).write(path,encoding="utf-8",xml_declaration=True)
        structure=analyze(path)
    body=xml.find("./"+TEI+"text/"+TEI+"body")
    ids=[n.get(XML_ID) for n in body.iter() if n.get(XML_ID)]
    require(len(ids)==len(set(ids)),"Duplicate candidate XML identifiers")
    require(not structure["link_classes"].get("active_original_isbe_target",0),
            "Unresolved active source links")
    batches=review_batches(rows)
    report={"schema":2,"scope":"Prioritization only, no automatic editorial approval",
            "screening_sha256":sha256(root/TRIAGE),"navigation_sha256":sha256(root/NAV),
            "sample_seed":SAMPLE_SEED,"sample_per_volume":SAMPLE_PER_VOLUME,
            "summary":{"articles":len(rows),
                       "reason_counts":dict(Counter(x for r in rows for x in r["reasons"])),
                       "documentary_status_counts":documentary["counts"],
                       "physical_page_queue":page_queue["summary"],
                       "review_batches":len(batches),
                       "pending_review_articles":sum(len(b["article_ids"]) for b in batches),
                       "pending_source_latin_words":sum(b["source_latin_words"] for b in batches),
                       "candidate_entries":structure["entry_count"],
                       "candidate_profile_findings":structure["profile_rule_findings"],
                       "candidate_link_classes":structure["link_classes"]},
            "exact_candidate_sample":[r for r in rows if "exact_candidate_visual_sample" in r["reasons"]],
            "review_word_budget":REVIEW_WORD_BUDGET,
            "review_batches":batches,
            "physical_page_cohorts":page_queue["cohorts"],
            "independent_units":page_queue["independent_units"],
            "known_missing_printed_folios":GAP,"articles":rows,
            "structure_inventory":structure,"publication_permitted":False}
    save(output,report)
    print(json.dumps(report["summary"]))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path("."))
    parser.add_argument("--output",type=Path,default=OUTPUT)
    args=parser.parse_args()
    build(args.root,args.output)


if __name__=="__main__":
    main()
