#!/usr/bin/env python3
"""Stage narrowly attested literal text edits through the existing cohort gate.

Inputs are explicit reviewed readings, not OCR output. Nothing inferred or
approved by this helper. All existing French drafts must be synchronized.
"""
import argparse
import copy
import json
from pathlib import Path
from scripts.integrate_isbe_candidate import verify_complete_repository
from scripts.migrate_isbe_manuscripts import record
from scripts.isbe_translation_jsonl import slots
from scripts.markdown_translation_bridge import compile_loaded_draft
from scripts.prepare_isbe_clean_correction import digest, require
from scripts.record_isbe_documentary_comparisons import LEDGER as COMPARISONS, decode, versions
from scripts.stage_isbe_correction_revisions import LEDGER, parse_ledger
from scripts.verify_isbe_correction_repository import prepare_repository_delta, read_text

def replace_once(text,before,after):
    require(bool(before) and before!=after and text.count(before)==1,
            "Expected exactly one attested changed string")
    return text.replace(before,after,1)

def prepare(root,request):
    ctx=verify_complete_repository(root)
    require(request["schema"]==1,"Unknown request schema")
    old_events=decode(read_text(root,COMPARISONS))
    active={e["article_id"]:e for e in old_events}
    by_obs={r["observation_id"]:r for r in ctx["observations"]}
    proposals=[]
    for item in request["entries"]:
        i=item["article_id"]
        require(i not in ctx["states"],"Expected unrevised source")
        a=ctx["articles"][i]
        row=record(a)
        require(row["source_key"]==item["source_key"],"Source identity mismatch")
        en=read_text(root,"editions/en/classic/"+i+".md")
        fr=read_text(root,"editions/fr/"+i+".md")
        require(digest(en)==item["source_markdown_sha256"] and fr is not None
                and digest(fr)==item["french_markdown_sha256"],"Manuscript pin mismatch")
        candidates=[(n,p,s) for n,p,s in slots(row) if item["source_before"] in s]
        require(len(candidates)==1,"Ambiguous source slot")
        n,p,src=candidates[0]
        revised=replace_once(src,item["source_before"],item["source_after"])
        patch,_=compile_loaded_draft(row,a,fr)
        old_units={(u["node"],u["part"]):u for u in patch["articles"][0]["units"]}
        old=old_units[n,p]
        target=replace_once(old["target"],item["french_before"],item["french_after"])
        prior=active[i]
        require(prior["event_id"]==item["previous_comparison"] and prior["outcome"]=="unresolved"
                and item["image_sha256"] in prior["notes"],"Prior visual comparison pin mismatch")
        refs=[e for e in prior["evidence"] if e["observation_id"]==item["observation_id"]
              and e["region_index"]==item["region_index"]]
        require(len(refs)==1,"Missing exact observed region")
        ev={**refs[0],"page_label":item["page_label"],"node":n,"part":p,
            "reading":item["source_after"],"image_sha256":item["image_sha256"]}
        require(by_obs[ev["observation_id"]]["regions"][ev["region_index"]]["unit_id"]==i,
                "Evidence article mismatch")
        sync={"node":n,"part":p,"before":old["target"],"after":target,
              "comparison_notes":"Restore the same printed pronunciation/original script; retain all other French wording."}
        if target==revised:
            sync["preserve_reason"]=old.get("reason") or "Historical original-language reading retained"
        proposals.append({"article_id":i,"correction_id":item["correction_id"],
                          "previous_correction_id":None,"kind":"text",
                          "source_article_sha256_before":row["source_article_sha256"],
                          "source_markdown_sha256_before":digest(en),
                          "french_draft_exists":True,"french_markdown_sha256_before":digest(fr),
                          "rationale":item["rationale"],"evidence":[ev],
                          "changes":[{"node":n,"part":p,"before":src,"after":revised}],
                          "french_sync":[sync]})
    delta=prepare_repository_delta(ctx,proposals)
    known=versions(ctx,parse_ledger(delta[LEDGER]))
    comparisons=[]
    for item in request["entries"]:
        i=item["article_id"]
        e=copy.deepcopy(active[i])
        e.update(event_id=item["correction_id"]+"-comparison",supersedes=e["event_id"],
                 correction_id=item["correction_id"],version=known[i][item["correction_id"]],
                 outcome="unresolved",unresolved=item["remaining"],
                 notes=e["notes"]+" Reopened the same complete image and prepared the exact attested literal correction; existing French draft synchronized. Other checks remain open.",
                 observation_count=len(ctx["observations"]))
        from scripts.stage_isbe_correction_revisions import json_line
        e["observation_prefix_sha256"]=digest("".join(json_line(x)+"\n" for x in ctx["observations"]))
        e["checks"]["prose"]={"status":"matches","notes":"Core prose and restored pronunciation agree with the visible entry; unresolved normalization is separately recorded."}
        if item.get("restored_original_script"):
            reading=item["restored_original_script"]
            require(reading in item["source_after"] and reading in item["french_after"],"Restored script absent")
            e["checks"]["original_scripts"]={"status":"matches","notes":"Restored the visibly printed original script "+reading+" in both manuscripts."}
        comparisons.append(e)
    return {"cohort_id":request["cohort_id"],"observations":[],
            "article_proposals":proposals,"independent_proposals":[],
            "reassessment_proposals":[],"comparison_proposals":comparisons,
            "unit_comparison_proposals":[]}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--request",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    batch=prepare(Path("."),json.loads(a.request.read_text()))
    a.output.write_text(json.dumps(batch,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({"prepared_corrections":len(batch["article_proposals"]),
                      "prepared_comparisons":len(batch["comparison_proposals"])}))

if __name__=="__main__":
    main()
