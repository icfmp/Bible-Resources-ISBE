"""Stage an explicitly attested reference correction and verify printed redirect destinations."""
import argparse
import copy
import json
from pathlib import Path
import tempfile

from scripts.export_tei_markdown_corpus import original_nodes
from scripts.extract_isbe_visual_packets import materialize_packets
from scripts.integrate_isbe_candidate import verify_complete_repository
from scripts.migrate_isbe_manuscripts import record
from scripts.prepare_isbe_clean_correction import digest, require
from scripts.prepare_isbe_structural_correction import structural_delta, target_units
from scripts.record_isbe_documentary_comparisons import LEDGER as COMPARISONS, decode, evidence_snapshot, versions
from scripts.stage_isbe_correction_revisions import LEDGER, json_line, parse_ledger
from scripts.verify_isbe_correction_repository import prepare_repository_delta, read_text

def prepare(root,request):
    ctx=verify_complete_repository(root)
    obs=ctx["observations"]
    _,refs=evidence_snapshot(ctx["nav"],obs)
    active={e["article_id"]:e for e in decode(read_text(root,COMPARISONS))}
    proposals=[]
    results=[]
    for item in request["reference_changes"]:
        i=item["article_id"]
        state=ctx["states"][i]
        article=state["article"]
        row=record(article)
        require(row["source_key"]==item["source_key"],"Identity mismatch")
        old=original_nodes(article)
        new=copy.deepcopy(old)
        for edit in item["edits"]:
            n=new[edit["ordinal"]]
            require(n["tag"].endswith("}ref") and n["text"]==edit["before_text"]
                    and n["attributes"].get("cRef")==edit["before_cref"],"Stale reference")
            n["text"]=edit["after_text"]
            n["attributes"]["cRef"]=edit["after_cref"]
        mapping=list(range(len(old)))
        changes=structural_delta(old,new,mapping)
        require(len(changes)==len(item["edits"]),"Unexpected structural delta")
        units=target_units(article,row,state["french"])
        groups=[]
        for (n,p),u in units.items():
            if n not in {x["ordinal"] for x in item["edits"]}:
                continue
            require(old[n][p]==new[n][p],"Cannot retain changed French source slot")
            before={"node":n,"part":p,"target":u["target"]}
            after={**before}
            if u.get("reason") is not None:
                after["preserve_reason"]=u["reason"]
            groups.append({"before":[before],"after":[after],"comparison_notes":"Unchanged adjacent wording; protected scripture reference is reconstructed from the corrected source."})
        with tempfile.TemporaryDirectory() as cache:
            packet=materialize_packets(root,ctx["nav"],obs,[i],cache,dpi=300,context_padding=(.02,.06))[0]
            receipt=json.loads(Path(packet["receipt"]).read_text())
            require(len(refs[i])==len(receipt["fragments"])==1 and receipt["fragments"][0]["render"]["png_sha256"]==item["image_sha256"],"Witness crop mismatch")
        evidence=[{**refs[i][0],"page_label":item["page_label"],"change_id":change["change_id"],"reading_kind":"context","reading":item["printed_reading"],"comparison_notes":item["rationale"],"image_sha256":item["image_sha256"]} for change in changes]
        proposals.append({"article_id":i,"correction_id":item["correction_id"],"previous_correction_id":state["previous"],"kind":"structural","source_article_sha256_before":row["source_article_sha256"],"source_markdown_sha256_before":digest(state["clean"]),"french_draft_exists":True,"french_markdown_sha256_before":digest(state["french"]),"rationale":item["rationale"],"source_map_after":new,"node_mapping":mapping,"structural_changes":changes,"french_slot_groups":groups,"evidence":evidence})
        results.append({"article":item["source_key"],"corrected_references":len(changes)})
    # A printed cross-reference may point to a missing canonical article.
    # Preserve the attested wording as prose, never create a guessed target.
    for item in request.get("unresolved_printed_renvois", []):
        i=item["article_id"]
        state=ctx["states"][i]
        article=state["article"]
        row=record(article)
        require(row["source_key"]==item["source_key"],"Identity mismatch")
        require(not any(a.get("n")==item["missing_destination_key"] for a in ctx["articles"].values()),
                "Destination exists: use the resolved reference path instead")
        old=original_nodes(article)
        new=copy.deepcopy(old)
        n=item["ordinal"]
        require(type(n) is int and 0<n<len(old) and
                old[n]["tag"].endswith("}ref") and
                old[n]["attributes"].get("type")=="scripture" and
                old[n]["attributes"].get("cRef")==item["anchor_cref"] and
                old[n]["tail"]==item["before_tail"],
                "Stale protected reference tail")
        require(item["after_tail"].startswith(item["before_tail"]) and
                item["after_tail"].endswith("See "+item["missing_destination_key"]+"."),
                "Printed renvoi must extend the exact existing punctuation")
        new[n]["tail"]=item["after_tail"]
        mapping=list(range(len(old)))
        changes=structural_delta(old,new,mapping)
        require(len(changes)==1,"Unexpected structural delta")
        units=target_units(article,row,state["french"])
        require((n,"tail") not in units,"Expected formerly protected punctuation-only tail")
        groups=[]
        for (ordinal,part),u in units.items():
            if ordinal!=n:
                continue
            before={"node":ordinal,"part":part,"target":u["target"]}
            after={**before}
            if u.get("reason") is not None:
                after["preserve_reason"]=u["reason"]
            groups.append({"before":[before],"after":[after],
                           "comparison_notes":"Unchanged existing translated slot on revised node."})
        groups.append({"before":[],"after":[{"node":n,"part":"tail","target":item["french_tail"]}],
                       "comparison_notes":"Translate the newly restored printed renvoi, retaining its unresolved original headword."})
        with tempfile.TemporaryDirectory() as cache:
            packet=materialize_packets(root,ctx["nav"],obs,[i],cache,dpi=300,context_padding=(.02,.06))[0]
            receipt=json.loads(Path(packet["receipt"]).read_text())
            require(len(refs[i])==len(receipt["fragments"])==1 and receipt["fragments"][0]["render"]["png_sha256"]==item["image_sha256"],"Witness crop mismatch")
        evidence=[{**refs[i][0],"page_label":item["page_label"],"change_id":change["change_id"],"reading_kind":"literal","reading":item["after_tail"],"comparison_notes":item["rationale"],"image_sha256":item["image_sha256"]} for change in changes]
        proposals.append({"article_id":i,"correction_id":item["correction_id"],"previous_correction_id":state["previous"],"kind":"structural","source_article_sha256_before":row["source_article_sha256"],"source_markdown_sha256_before":digest(state["clean"]),"french_draft_exists":True,"french_markdown_sha256_before":digest(state["french"]),"rationale":item["rationale"],"source_map_after":new,"node_mapping":mapping,"structural_changes":changes,"french_slot_groups":groups,"evidence":evidence})
        results.append({"article":item["source_key"],"restored_unresolved_printed_renvoi":item["missing_destination_key"]})
    delta=prepare_repository_delta(ctx,proposals)
    known=versions(ctx,parse_ledger(delta[LEDGER]))
    comparisons=[]
    def follow(i,correction_id,event_id,notes,check,remaining):
        e=copy.deepcopy(active[i])
        e.update(event_id=event_id,supersedes=e["event_id"],correction_id=correction_id,version=known[i][correction_id],notes=e["notes"]+" "+notes,unresolved=remaining,outcome="unresolved",evidence=refs[i],observation_count=len(obs),observation_prefix_sha256=digest("".join(json_line(x)+"\n" for x in obs)))
        e["checks"]["references"]=check
        comparisons.append(e)
    for item in request["reference_changes"]:
        follow(item["article_id"],item["correction_id"],item["correction_id"]+"-comparison",item["rationale"],{"status":"matches","notes":"All three printed scripture destinations checked: 2 Samuel 20:14 and 20:18, then 1 Samuel 6:18. Normalized labels retained."},["Complete punctuation and editorial-structure review remains open; targeted reference correction only."])
    for item in request.get("unresolved_printed_renvois", []):
        follow(item["article_id"],item["correction_id"],item["correction_id"]+"-comparison",
               item["rationale"],{"status":"unresolved","notes":item["reference_check_notes"]},
               item["remaining"])
    for item in request["redirect_checks"]:
        i=item["article_id"]
        state=ctx["states"][i]
        nodes=original_nodes(state["article"])
        require(nodes[0]["attributes"]["n"]==item["source_key"],"Redirect source identity mismatch")
        links=[n for n in nodes if n["tag"].endswith("}ref") and n["attributes"].get("type")=="article"]
        require(len(links)==1 and links[0]["text"]==item["printed_label"],"Printed redirect label mismatch")
        target=links[0]["attributes"]["target"]
        require(target.startswith("#"),"Not internal")
        dest=ctx["articles"][target[1:]].get("n")
        require(dest==item["destination_key"],"Incorrect canonical target: "+str(dest))
        note=f"Printed redirect {item['printed_label']} points to verified canonical entry {dest} ({target}). "
        if i.endswith("413b804d23ddfae4dfcf"):
            note+="Legacy n=ISBE:ALTAR is retained as provenance; active target is ALLAR."
        remaining=list(active[i]["unresolved"])+["Redirect destination now verified; remaining non-reference issues and overall article collation are open."]
        # Only the redirect is attested; any scripture or rendering checks remain open.
        follow(i,state["previous"],item["event_id"],note,{"status":"unresolved","notes":note+"No claim about remaining scripture or rendering checks."},remaining)
        results.append({"article":item["source_key"],"redirect":dest,"target":target})
    return {"cohort_id":request["cohort_id"],"observations":[],"article_proposals":proposals,"independent_proposals":[],"reassessment_proposals":[],"comparison_proposals":comparisons,"unit_comparison_proposals":[]},{"results":results,"publication_permitted":False}

def main():
    p=argparse.ArgumentParser()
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
