#!/usr/bin/env python3
"""Stage explicit same-structure clean corrections and existing-draft updates.

Pure preparation only: no files, branches or editorial approvals are written.
The original TEI and the frozen reconstruction path are never modified.
"""
from __future__ import annotations

import copy
import hashlib
import re

from scripts.export_tei_markdown_corpus import original_nodes, reassemble_nodes
from scripts.isbe_translation_jsonl import render, slots
from scripts.markdown_translation_bridge import compile_loaded_draft
from scripts.migrate_isbe_manuscripts import english_markdown, record, reconstruct_english
from scripts.select_translation_pilot import SOURCE_SHA256, stable_xml_fingerprint

# The legacy bridge already protects Hebrew and Greek. Extend the new path
# to Arabic script as well, including common combining/presentation forms.
ARABIC = re.compile(r"[\u0600-\u06ff\u0750-\u077f\u0870-\u089f\u08a0-\u08ff\ufb50-\ufdff\ufe70-\ufeff]+")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def layout(row):
    return [(number, prefix, [p[:2] if isinstance(p,list) else p for p in parts])
            for number,prefix,parts in row["blocks"]]


def plan_correction(article, clean_md, french_md, proposal):
    """Return one indivisible candidate bundle; callers must not apply parts.

    The caller must supply the inventory-expected French presence and hashes.
    The immutable corpus SHA remains the base pin until a later full freeze;
    the article fingerprint and exact manuscript hashes bind each revision.
    """
    before = record(article)
    require(proposal["article_id"] == before["article_id"] and
            proposal["source_article_sha256_before"] == before["source_article_sha256"] and
            proposal["source_markdown_sha256_before"] == digest(clean_md),
            "Stale source revision or wrong article")
    reconstruct_english(article, before, clean_md)
    expected = proposal["french_draft_exists"]
    require(type(expected) is bool and expected == (french_md is not None),
            "Existing French draft cannot be omitted or created")
    require(proposal["french_markdown_sha256_before"] ==
            (digest(french_md) if expected else None), "Stale French draft")
    require(nonempty(proposal["correction_id"]) and nonempty(proposal["rationale"]),
            "Missing correction identity or rationale")
    evidence = proposal["evidence"]
    require(isinstance(evidence,list) and evidence and all(
        isinstance(e,dict) and all(nonempty(e.get(k)) for k in
            ("observation_id","witness_sha256","page_label","reading"))
        for e in evidence), "Explicit documentary evidence required")
    old_slots = {(n,p):v for n,p,v in slots(before)}
    changes = {}
    revised = copy.deepcopy(article)
    nodes = list(revised.iter())
    for item in proposal["changes"]:
        key = (item["node"],item["part"])
        require(type(key[0]) is int and key in old_slots and key not in changes,
                "Unknown, protected or duplicate correction slot")
        require(item["before"] == old_slots[key] and nonempty(item["after"]) and
                item["before"] != item["after"], "Stale, empty or no-op correction")
        require("⟦ISBE:" not in item["after"] and "<!-- ISBE-" not in item["after"],
                "Reserved marker in correction")
        changes[key] = item["after"]
        setattr(nodes[key[0]],key[1],item["after"])
    require(bool(changes), "Empty correction")
    after = record(revised)
    require(layout(before) == layout(after), "Structural change requires separate reviewed mapping")
    new_clean = english_markdown(revised,after)
    reconstruct_english(revised,after,new_clean)
    old_nodes, new_nodes = list(article.iter()),list(revised.iter())
    require(len(old_nodes)==len(new_nodes), "Changed node inventory")
    for ordinal,(old,new) in enumerate(zip(old_nodes,new_nodes)):
        require(old.tag==new.tag and old.attrib==new.attrib, "Changed protected structure")
        for part in ("text","tail"):
            require(getattr(new,part)==changes.get((ordinal,part),getattr(old,part)),
                    "Unexpected text change outside declared slots")
    source_map = original_nodes(revised)
    require(stable_xml_fingerprint(reassemble_nodes(source_map)) ==
            after["source_article_sha256"], "Revised source map roundtrip failed")

    new_french = None
    sync = proposal["french_sync"]
    if expected:
        old_patch,_ = compile_loaded_draft(before,article,french_md)
        old_units = {(u["node"],u["part"]):u for u in old_patch["articles"][0]["units"]}
        require(isinstance(sync,list), "Existing French draft requires synchronization")
        updates = {}
        for item in sync:
            key = (item["node"],item["part"])
            require(key in changes and key not in updates and
                    item["before"] == old_units[key]["target"] and
                    nonempty(item["after"]) and nonempty(item["comparison_notes"]),
                    "Stale or unrelated French synchronization")
            require(ARABIC.findall(changes[key]) == ARABIC.findall(item["after"]),
                    "Restored Arabic script missing or altered")
            updates[key] = item
        require(set(updates)==set(changes), "Every changed source slot needs French comparison")
        targets, reasons = [], {}
        for n,p,source in slots(after):
            key = (n,p)
            old = old_units[key]
            update = updates.get(key)
            target = update["after"] if update else old["target"]
            reason = update.get("preserve_reason") if update else old.get("reason")
            if reason is not None:
                require(nonempty(reason), "Empty preservation reason")
                reasons[f"{n}:{p}"] = reason
            targets.append(target)
        new_french = render(after,targets,reasons)
        patch,_ = compile_loaded_draft(after,revised,new_french)
        new_units = {(u["node"],u["part"]):u for u in patch["articles"][0]["units"]}
        for key in old_units:
            if key not in changes:
                require(new_units[key]==old_units[key],"Unrelated French slot changed")
    else:
        require(sync is None, "Undrafted article must not receive new French translation")
    receipt = {
        "schema":1,"correction_id":proposal["correction_id"],
        "article_id":before["article_id"],"source_key":before["source_key"],
        "baseline_source_sha256":SOURCE_SHA256,
        "source_article_sha256_before":before["source_article_sha256"],
        "source_article_sha256_after":after["source_article_sha256"],
        "source_markdown_sha256_before":digest(clean_md),
        "source_markdown_sha256_after":digest(new_clean),
        "french_markdown_sha256_before":digest(french_md) if expected else None,
        "french_markdown_sha256_after":digest(new_french) if expected else None,
        "rationale":proposal["rationale"],"evidence":copy.deepcopy(evidence),
        "changes":copy.deepcopy(proposal["changes"]),"french_sync":copy.deepcopy(sync),
        "french_synchronization":"candidate_checked" if expected else "not_applicable",
        "comparative_review":"stale_requires_full_review" if expected else "not_started",
        "legacy_review_flags_must_be_retained":True,
        "documentary_evidence_verified":False,"editorial_approval":False,
        "atomic_commit_required":True,"publication_permitted":False,
    }
    return {"clean_markdown":new_clean,"french_markdown":new_french,
            "source_map":source_map,"receipt":receipt}
