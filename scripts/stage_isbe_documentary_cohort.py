#!/usr/bin/env python3
"""Stage one documentary cohort as an isolated, replayable Git candidate.

No ref movement, publication or inferred editorial approval.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from xml.etree import ElementTree as ET

from scripts.integrate_isbe_candidate import (
    assemble_complete, prepare_complete_delta, verify_complete_repository,
)
from scripts.prepare_isbe_clean_correction import digest, require
from scripts.prepare_isbe_documentary_cohorts import build_queue
from scripts.prepare_isbe_independent_units import LEDGER as UNITS, decode as decode_units, reconcile
from scripts.reassess_isbe_correction_evidence import (
    LEDGER as REASSESSMENTS, decode as decode_reassessments, effective_evidence, stale_ids,
)
from scripts.record_isbe_documentary_comparisons import (
    LEDGER as COMPARISONS, decode as decode_comparisons, evaluate, prepare_comparison_delta,
)
from scripts.stage_isbe_correction_revisions import LEDGER as CORRECTIONS, json_line, parse_ledger
from scripts.record_isbe_unit_comparisons import LEDGER as UNIT_COMPARISONS, decode as decode_unit_comparisons, encode as encode_unit_comparisons, evaluate as evaluate_units
from scripts.validate_isbe_documentary_pages import LEDGER as OBSERVATIONS, summarize
from scripts.validate_translation_identity import TEI, entries, sha256
from scripts.verify_isbe_correction_repository import candidate_commit, git, read_text

FIELDS = {"cohort_id","observations","article_proposals","independent_proposals",
          "reassessment_proposals","comparison_proposals","unit_comparison_proposals"}


def prepare_cohort(context, batch):
    require(set(batch)==FIELDS and all(isinstance(batch[k],list) for k in FIELDS-{"cohort_id"}),
            "Unexpected or missing cohort fields")
    require(any(batch[k] for k in FIELDS-{"cohort_id"}),"Empty cohort")
    nav=context["nav"]
    old_obs=context["observations"]
    queue=build_queue(nav,old_obs)
    matches=[c for c in queue["cohorts"] if c["cohort_id"]==batch["cohort_id"]]
    require(len(matches)==1,"Unknown fixed documentary cohort")
    cohort=matches[0]
    allowed={(cohort["volume"],p["page"]) for p in cohort["pages"]}
    require(all((r["volume"],r["page"]) in allowed for r in batch["observations"]),
            "New observation outside selected cohort")
    observations=old_obs+batch["observations"]
    summarize(nav,observations)
    # Corrections can span cohort boundaries, but must have at least one
    # actual evidence region in the selected cohort, not just an OCR guess.
    by_obs={r["observation_id"]:r for r in observations}
    for key in ("article_proposals","independent_proposals","reassessment_proposals","comparison_proposals","unit_comparison_proposals"):
        for event in batch[key]:
            refs=event["evidence"]
            require(any(e["observation_id"] in by_obs and
                        (by_obs[e["observation_id"]]["volume"],by_obs[e["observation_id"]]["page"]) in allowed
                        for e in refs),"Proposal has no evidence in selected cohort")
    candidate=dict(context,observations=observations)
    candidate["independent"]=reconcile(nav,observations,context["independent_events"],context["articles"])
    old_corrections=parse_ledger(context["ledger"])
    evidence=effective_evidence(old_corrections,context.get("reassessments",[]),nav,observations)
    candidate["stale_article_corrections"]=stale_ids(evidence,observations)
    delta={}
    if any(batch[k] for k in ("article_proposals","independent_proposals","reassessment_proposals")):
        changes,xml=prepare_complete_delta(candidate,batch["article_proposals"],
            batch["independent_proposals"],batch["reassessment_proposals"])
        delta.update(changes)
    else:
        xml=assemble_complete(candidate)
    corrections=parse_ledger(delta.get(CORRECTIONS,context["ledger"]))
    reassessments=decode_reassessments(delta[REASSESSMENTS]) if REASSESSMENTS in delta else context.get("reassessments",[])
    candidate["stale_article_corrections"]=stale_ids(
        effective_evidence(corrections,reassessments,nav,observations),observations)
    if batch["observations"]:
        raw=read_text(context["root"],str(OBSERVATIONS))
        require(raw is not None and raw.endswith("\n"),"Observation ledger missing or incomplete")
        delta[str(OBSERVATIONS)]=raw+"".join(json_line(r)+"\n" for r in batch["observations"])
    if batch["comparison_proposals"]:
        changes,comparison=prepare_comparison_delta(candidate,batch["comparison_proposals"],corrections)
        delta.update(changes)
    else:
        comparison=evaluate(candidate,decode_comparisons(read_text(context["root"],COMPARISONS)),corrections)
    current_units=decode_units(delta[UNITS]) if UNITS in delta else context["independent_events"]
    units=reconcile(nav,observations,current_units,context["articles"])
    unit_reviews=decode_unit_comparisons(read_text(context["root"],UNIT_COMPARISONS))
    new_reviews=batch["unit_comparison_proposals"]
    unit_review=evaluate_units(candidate,current_units,corrections,unit_reviews+new_reviews)
    if new_reviews:
        status={r["unit_id"]:r["status"] for r in unit_review["units"]}
        require(all(e["observation_count"]==len(observations) and status[e["unit_id"]]!="stale"
                    for e in new_reviews),"New unit comparison uses stale evidence or version")
        delta[UNIT_COMPARISONS]=encode_unit_comparisons(unit_reviews+new_reviews)
    body=xml.find("./"+TEI+"text/"+TEI+"body")
    report={"cohort_id":cohort["cohort_id"],"new_observations":len(batch["observations"]),
            "article_corrections":len(batch["article_proposals"]),
            "independent_proposals":len(batch["independent_proposals"]),
            "evidence_reassessments":len(batch["reassessment_proposals"]),
            "comparison_records":len(batch["comparison_proposals"]),
            "candidate_articles":len(entries(body)),
            "comparison_counts":comparison["counts"],"unit_comparison_counts":unit_review["counts"],
            "pending_independent_units":units["pending_units"],
            "new_french_drafts":0,"publication_permitted":False,
            "historical_fidelity_machine_certified":False}
    return delta,xml,report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path("."))
    parser.add_argument("--batch",type=Path,required=True)
    parser.add_argument("--expected-head",required=True)
    parser.add_argument("--output",type=Path,required=True,
                        help="New research directory outside checkout")
    args=parser.parse_args()
    root=args.root.resolve()
    out=args.output.resolve()
    require(not out.is_relative_to(root) and not out.exists(),"New output directory outside repository required")
    require(git(root,"rev-parse","HEAD").decode().strip()==args.expected_head,"Expected HEAD mismatch")
    context=verify_complete_repository(root)
    delta,xml,report=prepare_cohort(context,json.loads(args.batch.read_text(encoding="utf-8")))
    report["git_candidate"]=candidate_commit(root,args.expected_head,delta,
        "Prepare documentary cohort "+report["cohort_id"]+" (#163)")
    out.mkdir(parents=True,exist_ok=False)
    ET.register_namespace("",TEI[1:-1])
    target=out/"candidate.xml"
    ET.ElementTree(xml).write(target,encoding="utf-8",xml_declaration=True)
    report["candidate_sha256"]=sha256(target)
    (out/"cohort.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report,indent=2))


if __name__=="__main__":
    main()
