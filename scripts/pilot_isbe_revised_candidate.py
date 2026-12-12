#!/usr/bin/env python3
"""Build a read-only retained or synthetic revised ISBE verification candidate.

All fictitious observations and revisions stay in an isolated CI commit
object and temporary build directory. Never push or publish these bytes.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from xml.etree import ElementTree as ET

from scripts.export_tei_markdown_corpus import original_nodes
from scripts.integrate_isbe_candidate import assemble_complete, verify_complete_repository
from scripts.stage_isbe_documentary_cohort import prepare_cohort
from scripts.record_isbe_documentary_comparisons import CHECKS, evidence_snapshot
from scripts.record_isbe_unit_comparisons import version as unit_version
from scripts.prepare_isbe_documentary_cohorts import build_queue
from scripts.stage_isbe_correction_revisions import LEDGER as CORRECTIONS,parse_ledger
from scripts.prepare_isbe_clean_correction import plan_correction
from scripts.isbe_translation_jsonl import slots
from scripts.markdown_translation_bridge import compile_loaded_draft
from scripts.migrate_isbe_manuscripts import record
from scripts.prepare_isbe_clean_correction import digest,require
from scripts.prepare_isbe_independent_units import active_regions,evidence_refs,restored_id
from scripts.select_translation_pilot import stable_xml_fingerprint
from scripts.stage_isbe_correction_revisions import json_line,observation_digest,paths
from scripts.validate_isbe_documentary_pages import LEDGER as OBSERVATIONS
from scripts.validate_translation_identity import TEI,XML_ID,entries,sha256
from scripts.verify_isbe_correction_repository import candidate_commit,git,read_text


def pilot(root,out):
    context=verify_complete_repository(root)
    require(not context["states"] and not context["independent_events"] and
            not context["observations"], "Synthetic pilot requires the initial empty review ledgers")
    ident="isbe-e78e1f91782c8aaaffae"
    article=context["articles"][ident]
    row=record(article)
    en_path,fr_path,_=paths(ident)
    clean=read_text(root,en_path)
    fr=read_text(root,fr_path)
    require(fr is not None,"Pilot existing French draft missing")
    n,part,old=next(s for s in slots(row) if "general word" in s[2])
    patch,_=compile_loaded_draft(row,article,fr)
    old_fr=next(u["target"] for u in patch["articles"][0]["units"]
                if (u["node"],u["part"])==(n,part))
    nav=context["nav"]
    v=nav["articles"][ident]["volume"]
    page=620
    witness=nav["volumes"][v]
    missing="printed_only:synthetic-pilot-missing"
    non="non_article:synthetic-pilot-preface"
    def region(kind,unit,bbox):
        return {"kind":kind,"unit_id":unit,"label":"SYNTHETIC TEST ONLY",
                "notes":"Artificial fixture, not a historical observation",
                "bbox":bbox,"starts":True,"ends":True}
    observation={"volume":v,"page":page,"observation_id":"synthetic-pilot-observation",
                 "supersedes":None,"original_sha256":witness["original_sha256"],
                 "locator":witness["pages"][str(page)]["locator"],
                 "observer":"synthetic CI fixture, no documentary reading",
                 "inspection_notes":"No actual visual inspection; artificial candidate test",
                 "review_extent":"whole_page","coverage_notes":"Synthetic fixture only",
                 "printed_folio":{"status":"uncertain","label":None,"notes":"Synthetic"},
                 "regions":[region("article",ident,[0,0,0.5,1]),
                            region("printed_only",missing,[0.5,0,1,0.5]),
                            region("non_article",non,[0.5,0.5,1,1])]}
    marker=" SYNTHETIC PILOT ONLY "
    proposal={"article_id":ident,"correction_id":"synthetic-pilot-correction",
              "previous_correction_id":None,
              "source_article_sha256_before":row["source_article_sha256"],
              "source_markdown_sha256_before":digest(clean),
              "french_draft_exists":True,"french_markdown_sha256_before":digest(fr),
              "rationale":"Artificial end-to-end test, not a historical reading",
              "changes":[{"node":n,"part":part,"before":old,"after":old+marker}],
              "french_sync":[{"node":n,"part":part,"before":old_fr,"after":old_fr+marker,
                              "comparison_notes":"Synthetic synchronization"}],
              "evidence":[{"observation_id":observation["observation_id"],
                           "observation_sha256":observation_digest(observation),
                           "witness_sha256":witness["original_sha256"],
                           "page_label":f"PDF {v}:{page}","reading":marker,
                           "region_index":0,"node":n,"part":part}]}
    _,regions=active_regions(nav,[observation])
    restored=restored_id(missing)
    restored_key="ZZZ SYNTHETIC PILOT ONLY"
    last=entries(context["body"])[-1][0]
    def event(unit,kind):
        is_entry=kind=="restore_article"
        attrs={"type":"entry","n":restored_key,XML_ID:restored} if is_entry else {
            "type":"non-article","n":"Synthetic preface"}
        node=ET.Element(TEI+"div",attrs)
        ET.SubElement(node,TEI+"head",{"type":"index"} if is_entry else {}).text=attrs["n"]
        ET.SubElement(node,TEI+"p").text="Synthetic test content, not historical text."
        return {"event_id":unit+":1","unit_id":unit,"supersedes":None,
                "disposition":kind,"rationale":"Artificial CI fixture",
                "comparison_notes":"No historical reading asserted",
                "evidence":evidence_refs(regions[unit]),
                "article_id":restored if is_entry else None,"source_map":original_nodes(node),
                "insertion":{"previous":last,"next":None} if is_entry else None}
    bundle=plan_correction(article,clean,fr,proposal)
    receipt=bundle["receipt"]
    _,refs=evidence_snapshot(nav,[observation])
    comparison={"article_id":ident,"event_id":"synthetic-comparison","supersedes":None,
                "reviewer":"Synthetic test fixture","notes":"No historical reading asserted",
                "correction_id":proposal["correction_id"],"outcome":"compared",
                "version":{"source_article_sha256":receipt["source_article_sha256_after"],
                           "source_markdown_sha256":receipt["source_markdown_sha256_after"],
                           "french_markdown_sha256":receipt["french_markdown_sha256_after"]},
                "observation_count":1,"observation_prefix_sha256":digest(json_line(observation)+"\n"),
                "evidence":refs[ident],"checks":{k:{"status":"matches","notes":"Synthetic only"} for k in CHECKS},
                "unresolved":[]}
    cohort=next(c["cohort_id"] for c in build_queue(nav,[])["cohorts"]
                if c["volume"]==v and c["first_page"]<=page<=c["last_page"])
    independent=[event(missing,"restore_article"),event(non,"retain_non_article")]
    unit_reviews=[{"unit_id":e["unit_id"],"unit_event_id":e["event_id"],
                   "event_id":"review-"+e["event_id"],"supersedes":None,
                   "reviewer":"Synthetic test fixture","notes":"No historical reading asserted",
                   "correction_id":None,"outcome":"compared","version":unit_version(e,{}),
                   "observation_count":1,"observation_prefix_sha256":digest(json_line(observation)+"\n"),
                   "evidence":e["evidence"],"checks":{k:{"status":"matches","notes":"Synthetic only"} for k in CHECKS},
                   "unresolved":[]} for e in independent]
    batch={"cohort_id":cohort,"observations":[observation],"article_proposals":[proposal],
           "independent_proposals":independent,"reassessment_proposals":[],
           "comparison_proposals":[comparison],"unit_comparison_proposals":unit_reviews}
    delta,xml,cohort_report=prepare_cohort(context,batch)
    require(cohort_report["comparison_counts"].get("compared")==1,
            "Synthetic comparison record missing")
    require(cohort_report["unit_comparison_counts"].get("compared")==2,"Synthetic unit comparison missing")
    body=xml.find("./"+TEI+"text/"+TEI+"body")
    rebuilt={a.get(XML_ID):a for a in body}
    require(len(rebuilt)==len(context["articles"])+1 and restored in rebuilt,
            "Synthetic restored entry missing")
    require(all(stable_xml_fingerprint(a)==stable_xml_fingerprint(rebuilt[i])
                for i,a in context["articles"].items() if i!=ident),
            "Unrelated baseline article changed")
    require(marker in delta[en_path] and marker in delta[fr_path] and
            marker in "".join(rebuilt[ident].itertext()),"Synthetic correction not synchronized")
    require([p for p in delta if p.startswith("editions/fr/")]==[fr_path],
            "Unexpected French creation or change")
    head=git(root,"rev-parse","HEAD").decode().strip()
    commit=candidate_commit(root,head,delta,"SYNTHETIC ISBE PILOT - NEVER PUSH")
    require(not commit["ref_updated"],"Synthetic candidate ref moved")
    ET.register_namespace("",TEI[1:-1])
    out.mkdir(parents=True,exist_ok=True)
    target=out/"candidate.xml"
    require(not target.exists(),"Use empty pilot directory")
    ET.ElementTree(xml).write(target,encoding="utf-8",xml_declaration=True)
    report={"scope":"Synthetic candidate only; no actual documentary observation or correction",
            "baseline_articles":len(context["articles"]),"candidate_articles":len(rebuilt),
            "existing_french_drafts":context["summary"]["french_drafts"],
            "existing_french_drafts_synchronized":1,"new_french_drafts":0,
            "unchanged_baseline_articles":len(context["articles"])-1,
            "synthetic_restored_article":restored,"synthetic_restored_key":restored_key,
            "non_article_units_retained":1,"candidate_sha256":sha256(target),
            "git_candidate":commit,"cohort":cohort_report,"editorial_approval":False,"publication_permitted":False}
    (out/"pilot.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report,indent=2))
    return report


def retained_candidate(root, out):
    """Export the actual reviewed revisions for technical validation only."""
    context = verify_complete_repository(root)
    xml = assemble_complete(context)
    body = xml.find(f"./{TEI}text/{TEI}body")
    out.mkdir(parents=True, exist_ok=False)
    target = out / "candidate.xml"
    ET.register_namespace("", TEI[1:-1])
    ET.ElementTree(xml).write(target, encoding="utf-8", xml_declaration=True)
    report = {
        "scope": "Retained documentary revisions for technical validation",
        "baseline_articles": context["summary"]["source_articles"],
        "candidate_articles": len(entries(body)),
        "existing_french_drafts": context["summary"]["french_drafts"],
        "correction_events": context["summary"]["correction_events"],
        "candidate_sha256": sha256(target),
        "editorial_approval": False,
        "publication_permitted": False,
    }
    (out / "pilot.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path("."))
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--retained", action="store_true", help="Verify actual retained revisions")
    args=parser.parse_args()
    build = retained_candidate if args.retained else pilot
    build(args.root.resolve(), args.output.resolve())


if __name__=="__main__":
    main()
