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
from scripts.audit_scripture_ref_display import scan as scripture_scan
from scripts.audit_link_contexts import normalized, folded_letters
from scripts.index_isbe_page_navigation import require
from scripts.isbe_clean_ocr_triage import OUTPUT as TRIAGE, NAV
from scripts.isbe_pdf_witness import GAP, save
from scripts.consolidate_isbe_locators import crosses_gap
from scripts.integrate_isbe_candidate import verify_complete_repository, assemble_complete
from scripts.prepare_isbe_documentary_cohorts import build_queue
from scripts.record_isbe_documentary_comparisons import LEDGER, decode, evaluate
from scripts.verify_isbe_correction_repository import read_text
from scripts.validate_translation_identity import sha256, TEI, XML_ID
from scripts.isbe_clean_ocr_triage import json_digest

# Recomputable diagnostics are temporary; never retain them with manuscripts.
OUTPUT=Path("workspace/tmp/ocr-triage/clean-review-queue.json")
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
        orth=b.get("orthographic_screen",{})
        if orth.get("script_sequence_differences"):
            reasons.append("script_sequence_difference")
        if orth.get("literal_equivalence_status")=="literal_difference_despite_latin_match":
            reasons.append("literal_difference_despite_latin_match")
        if r.get("opening_stress_hyphen_candidate"):
            reasons.append("opening_stress_hyphen_candidate")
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
                  "observed_region_text_incomplete","script_sequence_difference",
                  "literal_difference_despite_latin_match"}:
        return 2
    if "unresolved_extent" in reasons:
        return 3
    if reasons & {"text_difference","length_requires_review","opening_stress_hyphen_candidate"}:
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


def reference_inventory(xml,sample_ids=()):
    """Read-only label/destination diagnostics; not historical semantic parity."""
    body=xml.find("./"+TEI+"text/"+TEI+"body")
    owners={}
    known=defaultdict(list)
    for article in body:
        ident,key=article.get(XML_ID),article.get("n")
        known[normalized(key)].append(ident)
        for node in article.iter():
            uid=node.get(XML_ID)
            if uid:
                require(uid not in owners,"Duplicate destination node ID")
                owners[uid]=(ident,key,node.tag)
    counts=Counter()
    findings=[]
    sample=[]
    for article in body:
        ident=article.get(XML_ID)
        for node in article.iter():
            label="".join(node.itertext()).strip()
            target=node.get("target","")
            if node.tag==TEI+"ref" and target.startswith("#"):
                require(target[1:] in owners,"Active target not in dictionary")
                dest,key,tag=owners[target[1:]]
                status=("target_is_section_node" if tag!=TEI+"div" or dest!=target[1:] else
                        "label_matches_destination_key" if normalized(label)==normalized(key) else
                        "label_separator_variant" if folded_letters(label)==folded_letters(key) else
                        "label_or_alias_requires_review")
                row={"article_id":ident,"ref_xml_id":node.get(XML_ID),"visible":label,
                     "target":target,"destination_article_id":dest,"destination_key":key,"status":status}
            elif node.tag==TEI+"seg" and node.get("type")=="unlinked-source-reference":
                candidates=known.get(normalized(label.rstrip(".")),[])
                status=("unlinked_unique_visible_key_candidate" if len(candidates)==1 else
                        "unlinked_ambiguous_visible_key" if candidates else "unlinked_no_exact_visible_key")
                row={"article_id":ident,"ref_xml_id":node.get(XML_ID),"visible":label,
                     "original_target":node.get("n"),"candidate_article_ids":candidates,"status":status}
            elif node.tag==TEI+"ref" and node.get("cRef") and ident in sample_ids:
                row={"article_id":ident,"ref_xml_id":node.get(XML_ID),"visible":label,
                     "cRef":node.get("cRef"),"status":"scripture_target_requires_separate_check"}
                sample.append(row)
                continue
            else:
                continue
            counts[status]+=1
            if status!="label_matches_destination_key":
                findings.append(row)
            if ident in sample_ids:
                sample.append(row)
    return {"scope":"Digital label and destination consistency only; no printed semantic approval",
            "counts":dict(counts),"findings":findings,"sample_reference_inventory":sample,
            "publication_permitted":False}


def historical_visual_pilot(root,rows):
    path=root/"workspace/reviews/1915-exact-candidate-visual-pilot-v1.json"
    if not path.is_file():
        return None
    pilot=json.loads(path.read_text(encoding="utf-8"))
    by_id={r["article_id"]:r for r in rows}
    articles=pilot["articles"]
    require(pilot["publication_permitted"] is False
            and len(articles)==len({r["article_id"] for r in articles})
            and all(r["documentary_approval"] is False for r in articles),
            "Visual pilot scope or inventory drift")
    fresh=[r["article_id"] for r in articles if r["article_id"] in by_id and
           r["source_markdown_sha256"]==by_id[r["article_id"]]["source_markdown_sha256"]]
    return {"report_sha256":sha256(path),"original_screening_sha256":pilot["screening_sha256"],
            "scope":"Historical visual pilot; source-byte freshness only, no new inspection",
            "summary":pilot["summary"],"unchanged_source_articles":len(fresh),
            "stale_or_missing_articles":len(articles)-len(fresh)}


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
        scripture=scripture_scan(path)
    references=reference_inventory(xml,{r["article_id"] for r in rows
                                  if "exact_candidate_visual_sample" in r["reasons"]})
    pilot=historical_visual_pilot(root,rows)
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
                       "candidate_link_classes":structure["link_classes"],
                       "dictionary_reference_diagnostics":references["counts"],
                       "scripture_reference_diagnostics":scripture["counts"],
                       "scripture_reference_candidates":scripture["candidate_count"]},
            "exact_candidate_sample":[r for r in rows if "exact_candidate_visual_sample" in r["reasons"]],
            "review_word_budget":REVIEW_WORD_BUDGET,
            "review_batches":batches,
            "physical_page_cohorts":page_queue["cohorts"],
            "independent_units":page_queue["independent_units"],
            "known_missing_printed_folios":GAP,"articles":rows,
            "structure_inventory":structure,"dictionary_reference_inventory":references,
            "scripture_reference_inventory":scripture,
            "historical_visual_pilot":pilot,"publication_permitted":False}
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
