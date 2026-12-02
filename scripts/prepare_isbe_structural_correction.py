#!/usr/bin/env python3
"""Prepare explicit structural source revisions; never infer translation alignment."""
from __future__ import annotations

import copy

from scripts.export_tei_markdown_corpus import original_nodes, reassemble_nodes
from scripts.isbe_translation_jsonl import render, slots
from scripts.markdown_translation_bridge import compile_loaded_draft
from scripts.migrate_isbe_manuscripts import english_markdown, record, reconstruct_english
from scripts.prepare_isbe_clean_correction import ARABIC, digest, nonempty, require
from scripts.select_translation_pilot import SOURCE_SHA256, stable_xml_fingerprint
from scripts.validate_translation_identity import TEI, XML_ID


def structural_delta(old, new, mapping):
    """Compare exact records after accounting for ordinal shifts.

    Mapped nodes remain in relative preorder; moving/reordering retained
    nodes is deliberately unsupported by this first structural path.
    """
    require(isinstance(mapping,list) and len(mapping)==len(old) and mapping[0]==0,
            "Explicit root and complete old-node mapping required")
    retained=[n for n in mapping if n is not None]
    require(all(type(n) is int and 0<=n<len(new) for n in retained) and
            retained==sorted(set(retained)), "Invalid or reordered node mapping")
    require(old[0]==new[0], "Canonical article root must remain identical")
    result=[]
    for i,j in enumerate(mapping):
        before=old[i]
        after=new[j] if j is not None else None
        if after is not None:
            require(before["tag"]==after["tag"], "Mapped node type changed; use explicit replacement")
            require(before["attributes"].get(XML_ID)==after["attributes"].get(XML_ID),
                    "Mapped node XML identity changed")
            normalized=copy.deepcopy(before)
            normalized["ordinal"]=j
            p=before["parent"]
            normalized["parent"]=mapping[p] if p is not None else None
            if normalized==after and (p is None or mapping[p] is not None):
                continue
        result.append({"change_id":"old:"+str(i),"before":before,"after":after})
    for j in sorted(set(range(len(new)))-set(retained)):
        result.append({"change_id":"new:"+str(j),"before":None,"after":new[j]})
    require(bool(result),"Empty structural correction")
    return result


def target_units(article,row,markdown):
    patch,_=compile_loaded_draft(row,article,markdown)
    return {(u["node"],u["part"]):u for u in patch["articles"][0]["units"]}


def plan_structural_correction(article,clean_md,french_md,proposal):
    before=record(article)
    require(proposal["article_id"]==before["article_id"] and
            proposal["source_article_sha256_before"]==before["source_article_sha256"] and
            proposal["source_markdown_sha256_before"]==digest(clean_md),
            "Stale structural source revision")
    reconstruct_english(article,before,clean_md)
    exists=proposal["french_draft_exists"]
    require(type(exists) is bool and exists==(french_md is not None) and
            proposal["french_markdown_sha256_before"]==(digest(french_md) if exists else None),
            "Missing or stale existing French draft")
    require(nonempty(proposal["correction_id"]) and nonempty(proposal["rationale"]),
            "Correction identity and rationale required")
    require(isinstance(proposal["evidence"],list) and bool(proposal["evidence"]),
            "Documentary evidence required")
    old_nodes=original_nodes(article)
    new_nodes=proposal["source_map_after"]
    revised=reassemble_nodes(new_nodes)
    require(original_nodes(revised)==new_nodes,"Noncanonical revised source map")
    require(all(isinstance(n["tag"],str) and n["tag"].startswith(TEI) for n in new_nodes),
            "Non-TEI element in source revision")
    ids=[n["attributes"][XML_ID] for n in new_nodes if XML_ID in n["attributes"]]
    require(len(ids)==len(set(ids)),"Duplicate article-local XML identity")
    mapping=proposal["node_mapping"]
    changes=structural_delta(old_nodes,new_nodes,mapping)
    require(changes==proposal["structural_changes"],"Structural change inventory does not match exact delta")
    after=record(revised)
    require((after["article_id"],after["source_key"])==(before["article_id"],before["source_key"]),
            "Canonical article identity changed")
    new_clean=english_markdown(revised,after)
    reconstruct_english(revised,after,new_clean)

    new_french=None
    sync=proposal["french_slot_groups"]
    if exists:
        old_units=target_units(article,before,french_md)
        new_slots={(n,p):v for n,p,v in slots(after)}
        changed_old={c["before"]["ordinal"] for c in changes if c["before"] is not None}
        changed_new={c["after"]["ordinal"] for c in changes if c["after"] is not None}
        # Only exact unaffected slots carry forward automatically; all others
        # are partitioned into explicit before/after editorial groups.
        automatic={}
        used_old=set()
        for (n,p),u in old_units.items():
            j=mapping[n]
            key=(j,p)
            if j is not None and n not in changed_old and j not in changed_new and new_slots.get(key)==u["source"]:
                automatic[key]=(u["target"],u.get("reason"))
                used_old.add((n,p))
        require(isinstance(sync,list),"Explicit French slot groups required")
        targets=dict(automatic)
        for group in sync:
            require(nonempty(group["comparison_notes"]) and (group["before"] or group["after"]),
                    "Empty or unattested French alignment group")
            for item in group["before"]:
                key=(item["node"],item["part"])
                require(key in old_units and key not in used_old and
                        item["target"]==old_units[key]["target"],
                        "Missing, duplicate, stale or unrelated old French slot")
                used_old.add(key)
            for item in group["after"]:
                key=(item["node"],item["part"])
                require(key in new_slots and key not in targets and nonempty(item["target"]),
                        "Unknown, duplicate or unrelated revised French slot")
                require(ARABIC.findall(new_slots[key])==ARABIC.findall(item["target"]),
                        "Arabic script changed")
                reason=item.get("preserve_reason")
                require(reason is None or nonempty(reason),"Invalid preservation reason")
                targets[key]=(item["target"],reason)
        require(used_old==set(old_units) and set(targets)==set(new_slots),
                "French alignment does not cover every changed old/new slot")
        values=[]
        reasons={}
        for n,p,_ in slots(after):
            value,reason=targets[(n,p)]
            values.append(value)
            if reason is not None:
                reasons[f"{n}:{p}"]=reason
        new_french=render(after,values,reasons)
        rebuilt=target_units(revised,after,new_french)
        for key,(value,reason) in automatic.items():
            require(rebuilt[key]["target"]==value and rebuilt[key].get("reason")==reason,
                    "Unrelated French slot changed")
    else:
        require(sync is None,"Undrafted article must not receive new translation")
    receipt={
        "schema":1,"kind":"structural","correction_id":proposal["correction_id"],
        "article_id":before["article_id"],"source_key":before["source_key"],
        "baseline_source_sha256":SOURCE_SHA256,
        "source_article_sha256_before":before["source_article_sha256"],
        "source_article_sha256_after":after["source_article_sha256"],
        "source_markdown_sha256_before":digest(clean_md),
        "source_markdown_sha256_after":digest(new_clean),
        "french_markdown_sha256_before":digest(french_md) if exists else None,
        "french_markdown_sha256_after":digest(new_french) if exists else None,
        "rationale":proposal["rationale"],"evidence":copy.deepcopy(proposal["evidence"]),
        "node_mapping":copy.deepcopy(mapping),"structural_changes":copy.deepcopy(changes),
        "french_slot_groups":copy.deepcopy(sync),
        "french_synchronization":"candidate_checked" if exists else "not_applicable",
        "comparative_review":"stale_requires_full_review" if exists else "not_started",
        "legacy_review_flags_must_be_retained":True,"documentary_evidence_verified":False,
        "editorial_approval":False,"atomic_commit_required":True,"publication_permitted":False,
    }
    return {"clean_markdown":new_clean,"french_markdown":new_french,
            "source_map":copy.deepcopy(new_nodes),"receipt":receipt}
