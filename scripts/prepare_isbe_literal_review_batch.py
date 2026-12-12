#!/usr/bin/env python3
"""Stage explicit visually attested literal restorations, never OCR guesses.

Each article is independently preflighted. A rejected request is reported
rather than silently dropped or allowed to block unrelated corrections.
The accepted cohort still passes the existing atomic documentary gate.
"""
import argparse
import copy
import json
from pathlib import Path
import tempfile

from scripts.extract_isbe_visual_packets import materialize_packets
from scripts.integrate_isbe_candidate import verify_complete_repository
from scripts.isbe_translation_jsonl import slots
from scripts.markdown_translation_bridge import compile_loaded_draft
from scripts.migrate_isbe_manuscripts import record
from scripts.prepare_isbe_clean_correction import digest, require
from scripts.record_isbe_documentary_comparisons import (
    CHECKS, LEDGER as COMPARISONS, decode, evidence_snapshot, versions,
)
from scripts.stage_isbe_correction_revisions import (
    LEDGER, baseline_state, json_line, make_revision, parse_ledger,
)
from scripts.verify_isbe_correction_repository import prepare_repository_delta, read_text

def replace_once(value,before,after):
    require(bool(before) and value.count(before)==1,"Exact single occurrence required: "+repr(before))
    return value.replace(before,after,1)

def bind_regions(receipt, refs, item):
    """Pin every observed fragment, preserving order and exact render identity."""
    declared=item.get("regions")
    if declared is None:
        declared=[{k:item[k] for k in ("observation_id","region_index","page_label","image_sha256")}]
    fragments=receipt["fragments"]
    regions=receipt["spec"]["regions"]
    require(isinstance(declared,list) and bool(declared)
            and len(declared)==len(fragments)==len(regions)==len(refs),
            "Request must bind every complete observed region")
    bindings=[]
    seen=set()
    for pin,fragment,region,ref in zip(declared,fragments,regions,refs):
        locator=(pin["observation_id"],pin["region_index"])
        require(locator not in seen and type(pin["region_index"]) is int
                and locator==(region["observation_id"],region["region_index"])
                and locator==(ref["observation_id"],ref["region_index"])
                and region["printed_folio"]["label"]==pin["page_label"]
                and fragment["render"]["png_sha256"]==pin["image_sha256"],
                "Re-rendered image or region pin mismatch")
        seen.add(locator)
        bindings.append((ref,{**item,**pin}))
    return bindings

def packet_provenance(item):
    fields = {key: item[key] for key in ("packet_run", "packet_job", "packet_renderer") if key in item}
    if set(fields) == {"packet_renderer"}:
        require(isinstance(fields["packet_renderer"], str) and bool(fields["packet_renderer"]),
                "Local evidence requires a renderer version")
    else:
        require(set(fields) == {"packet_run", "packet_job"} and
                all(type(value) is int and value > 0 for value in fields.values()),
                "Provide both Actions IDs or the exact local renderer")
    return fields


def reviewed_fragments(item, count):
    indices = item.get("reviewed_fragments", list(range(count)))
    require(isinstance(indices, list) and bool(indices)
            and all(type(index) is int and 0 <= index < count for index in indices)
            and indices == sorted(set(indices)),
            "Reviewed fragments must be distinct, ordered packet indices")
    return indices


def group_edits(row,old_units,edits,ref,item,bindings=None):
    originals={(n,p):s for n,p,s in slots(row)}
    changes={}
    targets={}
    evidence=[]
    inspected = reviewed_fragments(item, len(bindings)) if bindings is not None else []
    require(bool(edits),"No declared edits")
    for edit in edits:
        b,a=edit["before"],edit["after"]
        require(b!=a,"No-op English edit")
        matches=[k for k,s in originals.items() if b in s]
        require(len(matches)==1,"Ambiguous or absent English slot: "+repr(b))
        key=matches[0]
        n,p=key
        require(key in old_units,"Missing corresponding French slot")
        changes[key]=replace_once(changes.get(key,originals[key]),b,a)
        old=old_units[key]
        targets[key]=replace_once(targets.get(key,old["target"]),edit["french_before"],edit["french_after"])
        selected_ref,selected_item=ref,item
        if bindings is not None:
            pos=edit.get("evidence_region",0 if len(bindings)==1 else None)
            require(type(pos) is int and pos in inspected,
                    "Every edit must select an exact pinned fragment that was reviewed")
            selected_ref,selected_item=bindings[pos]
        evidence.append({**selected_ref,"page_label":selected_item["page_label"],"node":n,"part":p,
                         "reading":a,"image_sha256":selected_item["image_sha256"],
                         **packet_provenance(selected_item)})
    en=[]
    fr=[]
    for (n,p),value in changes.items():
        key=(n,p)
        old=old_units[key]
        en.append({"node":n,"part":p,"before":originals[key],"after":value})
        sync={"node":n,"part":p,"before":old["target"],"after":targets[key],
              "comparison_notes":"Explicitly reviewed corresponding French slot; retain unrelated wording."}
        if targets[key]==value:
            sync["preserve_reason"]=old.get("reason") or "Historical reading retained"
        fr.append(sync)
    return en,fr,evidence

def prepare_one(root,ctx,item,packet,refs):
    i=item["article_id"]
    en=read_text(root,"editions/en/classic/"+i+".md")
    fr=read_text(root,"editions/fr/"+i+".md")
    state = ctx["states"].get(i)
    if state is None:
        state = baseline_state(ctx["articles"][i], ctx["inventory"][i], fr)
    require(item.get("previous_correction_id") == state["previous"], "Stale correction base")
    article=state["article"]
    row=record(article)
    require(row["source_key"]==item["source_key"],"Source identity mismatch")
    require(digest(en)==item["source_markdown_sha256"] and fr is not None
            and en == state["clean"] and fr == state["french"],"Manuscript pin mismatch")
    receipt=json.loads(Path(packet["receipt"]).read_text())
    provenance = packet_provenance(item)
    if "packet_renderer" in provenance:
        require(provenance["packet_renderer"] == receipt["spec"]["renderer"],
                "Local packet renderer does not match the verified render")
    bindings=bind_regions(receipt,refs,item)
    patch,_=compile_loaded_draft(row,article,fr)
    old_units={(u["node"],u["part"]):u for u in patch["articles"][0]["units"]}
    changes,sync,evidence=group_edits(row,old_units,item["edits"],{},item,bindings)
    proposal={"article_id":i,"correction_id":item["correction_id"],
              "previous_correction_id":state["previous"],"kind":"text",
              "source_article_sha256_before":row["source_article_sha256"],
              "source_markdown_sha256_before":digest(en),"french_draft_exists":True,
              "french_markdown_sha256_before":digest(fr),
              "rationale":"Targeted literal restoration from directly inspected historical crops. "+item["remaining"][0],
              "evidence":evidence,"changes":changes,"french_sync":sync}
    # Reuse the production revision planner, including source/target scripts,
    # exact structural slot preservation and evidence binding, before accepting.
    make_revision(state,proposal,ctx["nav"],ctx["observations"],active_only=True)
    return proposal

def prepare(root,request):
    ctx=verify_complete_repository(root)
    require(request["schema"]==1,"Unknown request schema")
    items=request["entries"]
    ids=[x["article_id"] for x in items]
    require(bool(ids) and len(ids)==len(set(ids)),"Duplicate or empty request")
    old_events=decode(read_text(root,COMPARISONS))
    active={e["article_id"]:e for e in old_events}
    _,refs=evidence_snapshot(ctx["nav"],ctx["observations"])
    proposals=[]
    accepted=[]
    rejected=[]
    with tempfile.TemporaryDirectory(prefix="isbe-attested-") as cache:
        packets=materialize_packets(root,ctx["nav"],ctx["observations"],ids,cache,dpi=300,context_padding=(0.02,0.06))
        by_id={p["unit_id"]:p for p in packets}
        for item in items:
            try:
                proposal=prepare_one(root,ctx,item,by_id[item["article_id"]],refs[item["article_id"]])
            except (ValueError, KeyError) as error:
                rejected.append({"article_id":item["article_id"],"source_key":item["source_key"],"error":str(error)})
                continue
            proposals.append(proposal)
            accepted.append(item)
    require(bool(proposals),"Every correction rejected: "+json.dumps(rejected,ensure_ascii=False))
    delta=prepare_repository_delta(ctx,proposals)
    known=versions(ctx,parse_ledger(delta[LEDGER]))
    comparisons=[]
    for item in accepted:
        i=item["article_id"]
        old=active.get(i)
        checks={k:{"status":"not_checked","notes":"Targeted literal review only; complete check remains open."} for k in CHECKS}
        checks["prose"]={"status":"unresolved","notes":"Declared literal corrections checked against image. Remaining whole-article collation is open."}
        pins=item.get("regions",[{"image_sha256":item.get("image_sha256")}])
        inspected = reviewed_fragments(item, len(pins))
        if len(inspected) == len(pins):
            checks["boundaries"]={"status":"matches","notes":"All recorded article regions and surrounding context inspected."}
        image_hashes=", ".join(pins[index]["image_sha256"] for index in inspected)
        if "packet_renderer" in item:
            origin = f'local render with {item["packet_renderer"]} from the pinned witness'
        else:
            origin = f'run {item["packet_run"]}, job {item["packet_job"]}'
        e={"article_id":i,"event_id":item["correction_id"]+"-comparison",
           "supersedes":old["event_id"] if old else None,"correction_id":item["correction_id"],
           "version":known[i][item["correction_id"]],"outcome":"unresolved",
           "checks":checks,"unresolved":item["remaining"],
           "reviewer":"ChatGPT GPT-6.2 documentary comparison",
           "notes":f'{item["remaining"][0]} Directly inspected {len(inspected)} of {len(pins)} 300 dpi crops, {origin}, image SHA-256 {image_hashes}. Existing French draft synchronized.',
           "evidence":refs[i],"observation_count":len(ctx["observations"]),
           "observation_prefix_sha256":digest("".join(json_line(x)+"\n" for x in ctx["observations"]))}
        comparisons.append(e)
    batch={"cohort_id":request["cohort_id"],"observations":[],
           "article_proposals":proposals,"independent_proposals":[],
           "reassessment_proposals":[],"comparison_proposals":comparisons,
           "unit_comparison_proposals":[]}
    report={"requested_articles":len(items),"accepted_articles":len(accepted),
            "accepted_literal_edits":sum(len(x["edits"]) for x in accepted),
            "rejected_articles":rejected,"accepted_ids":[x["article_id"] for x in accepted],
            "publication_permitted":False}
    return batch,report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--request",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--report",type=Path,required=True)
    a=p.parse_args()
    batch,report=prepare(Path("."),json.loads(a.request.read_text()))
    a.output.write_text(json.dumps(batch,ensure_ascii=False,indent=2)+"\n")
    a.report.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps(report,ensure_ascii=False))

if __name__=="__main__":
    main()
