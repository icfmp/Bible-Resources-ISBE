#!/usr/bin/env python3
"""Bind independent print units to candidate restorations, without publishing.

The frozen dictionary inventory is unchanged. Restored entries can be
assembled in a separate candidate TEI; non-article units retain exact maps
and witness regions separately instead of becoming artificial SWORD keys.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path

from scripts.export_tei_markdown_corpus import original_nodes, reassemble_nodes, original_markdown
from scripts.migrate_isbe_manuscripts import english_markdown, record, reconstruct_english
from scripts.prepare_isbe_clean_correction import digest, nonempty, require
from scripts.select_translation_pilot import SOURCE_SHA256, stable_xml_fingerprint
from scripts.stage_isbe_correction_revisions import json_line, observation_digest
from scripts.validate_isbe_documentary_pages import summarize
from scripts.validate_translation_identity import TEI, XML_ID, entries

LEDGER = "editorial/documentary/independent-units.jsonl"
HEADER = {"schema":1,"kind":"independent_print_unit_candidates",
          "baseline_source_sha256":SOURCE_SHA256}


def encode(events):
    return "".join(json_line(r)+"\n" for r in [HEADER,*events])


def decode(raw):
    lines=raw.splitlines()
    require(bool(lines),"Missing independent unit ledger")
    header,*events=[json.loads(line) for line in lines]
    require(header==HEADER and raw==encode(events),"Invalid independent unit ledger")
    return events


def active_regions(nav, observations):
    report=summarize(nav,observations)
    latest={(r["volume"],r["page"]):r for r in observations}
    regions=defaultdict(list)
    for (v,p),row in sorted(latest.items()):
        for i,region in enumerate(row["regions"]):
            if region["kind"] in ("non_article","printed_only"):
                regions[region["unit_id"]].append((row,i,region))
    return report,regions


def evidence_refs(regions):
    return [{"observation_id":row["observation_id"],
             "observation_sha256":observation_digest(row),
             "witness_sha256":row["original_sha256"],
             "volume":row["volume"],"page":row["page"],"region_index":i}
            for row,i,_ in regions]


def restored_id(unit):
    return "isbe-restored-"+digest(unit)[:20]


def plan_unit(event, report, regions, articles):
    unit=event["unit_id"]
    require(unit in regions and nonempty(event["rationale"]) and
            nonempty(event["comparison_notes"]),"Unobserved unit or missing comparison")
    observed=report["units"][unit]
    require(event["evidence"]==evidence_refs(regions[unit]),
            "Incomplete, stale or reordered independent unit evidence")
    kind=event["disposition"]
    require(kind in ("unresolved","existing_article","restore_article","retain_non_article"),
            "Unknown independent unit disposition")
    if kind=="unresolved":
        require(event["source_map"] is None and event["article_id"] is None and
                event["insertion"] is None,"Unresolved unit cannot assemble content")
        return {"disposition":kind}
    require(observed["boundary_status"]=="complete_observed",
            "Complete observed boundaries required")
    if kind=="existing_article":
        require(observed["kind"]=="printed_only" and event["article_id"] in articles and
                event["source_map"] is None and event["insertion"] is None,
                "Invalid existing-article reconciliation")
        return {"disposition":kind,"article_id":event["article_id"]}
    source_map=event["source_map"]
    node=reassemble_nodes(source_map)
    require(original_nodes(node)==source_map and all(
        isinstance(n.tag,str) and n.tag.startswith(TEI) for n in node.iter()),
        "Invalid or noncanonical independent source map")
    fingerprint=stable_xml_fingerprint(node)
    if kind=="restore_article":
        ident=restored_id(unit)
        require(observed["kind"]=="printed_only" and event["article_id"]==ident and
                node.get(XML_ID)==ident and node.tag==TEI+"div" and node.get("type")=="entry" and
                nonempty(node.get("n")) and "|" not in node.get("n") and "\n" not in node.get("n") and
                len(node) and node[0].tag==TEI+"head" and node[0].get("type")=="index",
                "Restored entry identity, key or profile invalid")
        require(ident not in articles,"Restored ID conflicts with existing article")
        insertion=event["insertion"]
        require(isinstance(insertion,dict) and set(insertion) in ({"previous","next"},{"previous","next","position"}),
                "Explicit adjacent baseline insertion anchors required")
        if "position" in insertion:
            require(type(insertion["position"]) is int and insertion["position"]>=1,
                    "Explicit insertion position must be a positive integer")
        row=record(node)
        md=english_markdown(node,row)
        reconstruct_english(node,row,md)
        return {"disposition":kind,"article_id":ident,"source_key":node.get("n"),
                "insertion":copy.deepcopy(insertion),"source_map":source_map,
                "source_article_sha256":fingerprint,"markdown":md,
                "french_status":"not_started","french_markdown":None}
    require(observed["kind"]=="non_article" and event["article_id"] is None and
            event["insertion"] is None and node.tag==TEI+"div" and
            node.get("type")=="non-article","Non-article unit cannot become a dictionary entry")
    require(nonempty(node.get("n")),"Non-article label required")
    return {"disposition":kind,"source_map":source_map,
            "source_unit_sha256":fingerprint,
            "markdown":original_markdown(node,source_digest=fingerprint),
            "french_status":"not_applicable"}


def reconcile(nav, observations, events, articles):
    """Keep historical events, reject stale evidence for active restorations.

    Earlier revisions remain recorded but are not used in candidate assembly.
    Superseded evidence must be explicitly reassessed in a new revision.
    """
    report,regions=active_regions(nav,observations)
    active,seen={},set()
    for event in events:
        unit=event["unit_id"]
        eid=event["event_id"]
        require(nonempty(eid) and eid not in seen and
                event["supersedes"]==(active[unit]["event_id"] if unit in active else None),
                "Duplicate or broken independent-unit revision")
        require(unit.startswith(("non_article:","printed_only:")),"Invalid independent unit ID")
        seen.add(eid)
        active[unit]=event
    states={}
    stale=[]
    for unit,event in active.items():
        if unit not in regions or event["evidence"]!=evidence_refs(regions[unit]):
            stale.append(unit)
            continue
        states[unit]=plan_unit(event,report,regions,articles)
    pending=sorted(set(regions)-set(states))
    return {"states":states,"stale_units":sorted(stale),"pending_units":pending,
            "observed_independent_units":len(regions),"documentary_clean_approvals":0,
            "publication_permitted":False}


def assemble_dictionary(root, reconciliation):
    """Assemble restored entries only; preserve baseline order and other XML."""
    require(not reconciliation["stale_units"],"Stale independent-unit evidence blocks candidate assembly")
    xml=copy.deepcopy(root)
    body=xml.find("./"+TEI+"text/"+TEI+"body")
    baseline=entries(body)
    base_ids=[ident for ident,_ in baseline]
    gaps={(base_ids[i-1] if i else None,
           base_ids[i] if i<len(base_ids) else None):i for i in range(len(base_ids)+1)}
    added=defaultdict(list)
    keys={key.casefold() for _,key in baseline}
    all_ids={n.get(XML_ID) for n in xml.iter() if n.get(XML_ID)}
    for unit,state in sorted(reconciliation["states"].items()):
        if state["disposition"]!="restore_article":
            continue
        anchors=state["insertion"]
        gap=(anchors["previous"],anchors["next"])
        require(gap in gaps,"Restored entry insertion anchors are not adjacent")
        key=state["source_key"].casefold()
        require(key not in keys,"Restored key collides with existing dictionary entry")
        keys.add(key)
        node=reassemble_nodes(state["source_map"])
        for n in node.iter():
            uid=n.get(XML_ID)
            if uid:
                require(uid not in all_ids,"Restored entry XML identity collision")
                all_ids.add(uid)
        added[gaps[gap]].append((anchors.get("position"),node))
    # Each gap is ordered by explicit editorial positions, never by ID or
    # alphabetic guesswork. A lone entry may omit position for compatibility.
    for pos in sorted(added,reverse=True):
        group=added[pos]
        if len(group)==1 and group[0][0] is None:
            ordered=group
        else:
            require(all(type(position) is int for position,_ in group) and
                    sorted(position for position,_ in group)==list(range(1,len(group)+1)),
                    "Restored entries need unique consecutive explicit positions")
            ordered=sorted(group,key=lambda item:item[0])
        for _,node in reversed(ordered):
            body.insert(pos,node)
    restored={s["article_id"] for s in reconciliation["states"].values()
              if s["disposition"]=="restore_article"}
    require([pair for pair in entries(body) if pair[0] not in restored]==baseline,
            "Baseline entry inventory changed")
    ids=set()
    for n in xml.iter():
        uid=n.get(XML_ID)
        if uid:
            require(uid not in ids,"Duplicate XML identity in assembled candidate")
            ids.add(uid)
    for ref in body.iter(TEI+"ref"):
        target=ref.get("target","")
        if target.startswith("#"):
            require(target[1:] in ids,"Unresolved internal candidate reference")
    return xml


def candidate_files(reconciliation):
    """Deterministic sidecar files; no French files or release assets."""
    require(not reconciliation["stale_units"],"Stale independent-unit evidence")
    files={}
    for unit,state in reconciliation["states"].items():
        if state["disposition"] not in ("restore_article","retain_non_article"):
            continue
        stem=unit.replace(":","--")
        base="editorial/documentary/units/"+stem
        files[base+".json"]=json_line(state["source_map"])+"\n"
        files[base+".md"]=state["markdown"]
    return files
