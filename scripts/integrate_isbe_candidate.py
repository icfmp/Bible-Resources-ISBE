#!/usr/bin/env python3
"""Integrate independent print units with the verified correction repository.

Candidate-only: no branch movement, no editorial approval, no publishing.
"""
from __future__ import annotations

from pathlib import Path

from scripts.prepare_isbe_clean_correction import digest, require
from scripts.prepare_isbe_independent_units import (
    LEDGER, active_regions, assemble_dictionary, candidate_files, decode,
    encode, plan_unit, reconcile,
)
from scripts.stage_isbe_correction_revisions import parse_ledger
from scripts.reassess_isbe_correction_evidence import (
    LEDGER as REASSESSMENTS, decode as decode_reassessments, encode as encode_reassessments,
    effective_evidence, stale_ids,
)
from scripts.verify_isbe_correction_repository import (
    read_text, revised_xml, verify_repository, prepare_repository_delta,
)
from scripts.validate_translation_identity import TEI, XML_ID, entries

ARCHIVE = "editorial/documentary/unit-revisions"


def archived_files(nav, observations, events, articles):
    """Revalidate each historical event against its cited observation snapshot.

    Preserve exact previous sidecars even if later evidence is superseded.
    Active evidence is checked separately before candidate assembly.
    """
    positions = {row["observation_id"]: i for i,row in enumerate(observations)}
    files = {}
    seen = set()
    for event in events:
        eid = event["event_id"]
        require(eid not in seen, "Duplicate independent unit event")
        seen.add(eid)
        refs = event["evidence"]
        require(bool(refs) and all(e["observation_id"] in positions for e in refs),
                "Unknown historical independent-unit observation")
        cutoff = max(positions[e["observation_id"]] for e in refs) + 1
        report, regions = active_regions(nav, observations[:cutoff])
        state = plan_unit(event, report, regions, articles)
        prefix = ARCHIVE + "/" + digest(eid)
        for name,value in candidate_files({"states":{event["unit_id"]:state},
                                           "stale_units":[]}).items():
            suffix = Path(name).suffix
            files[prefix+suffix] = value
    return files


def verify_files(root, files):
    expected = set(files)
    actual = {str(p.relative_to(root)) for p in (root / ARCHIVE).glob("*") if p.is_file()}
    require(actual == expected, "Independent unit sidecar inventory differs")
    for path,raw in files.items():
        require(read_text(root,path)==raw, "Independent unit sidecar bytes differ: "+path)


def stale_article_corrections(events, observations):
    active = {(r["volume"],r["page"]):r["observation_id"] for r in observations}
    active_ids = set(active.values())
    return sorted({event["receipt"]["correction_id"] for event in events
                   if any(e["observation_id"] not in active_ids
                          for e in event["proposal"]["evidence"])})


def verify_complete_repository(root, *, proposed_french_ids=()):
    context = verify_repository(root, proposed_french_ids=proposed_french_ids)
    raw = read_text(context["root"], LEDGER)
    require(raw is not None, "Independent unit ledger missing")
    events = decode(raw)
    nav,obs,articles = context["nav"],context["observations"],context["articles"]
    result = reconcile(nav,obs,events,articles)
    files = archived_files(nav,obs,events,articles)
    verify_files(context["root"],files)
    reassessments = decode_reassessments(read_text(context["root"],REASSESSMENTS))
    evidence = effective_evidence(parse_ledger(context["ledger"]),reassessments,nav,obs)
    context.update(independent_events=events,independent=result,
                   independent_archive=files,reassessments=reassessments,
                   stale_article_corrections=stale_ids(evidence,obs))
    return context


def assemble_complete(context, *, independent=None):
    require(not context["stale_article_corrections"],
            "Superseded article correction evidence requires reassessment")
    result = context["independent"] if independent is None else independent
    xml = assemble_dictionary(revised_xml(context),result)
    body = xml.find("./"+TEI+"text/"+TEI+"body")
    keys = entries(body)
    base = set(context["articles"])
    restored = {s["article_id"] for s in result["states"].values()
                if s["disposition"]=="restore_article"}
    require({i for i,_ in keys} == base | restored,"Candidate article inventory mismatch")
    # Dictionary internal references must resolve inside the dictionary body,
    # not merely to a header ID omitted by the SWORD entry adapter.
    ids = {n.get(XML_ID) for n in body.iter() if n.get(XML_ID)}
    for ref in body.iter(TEI+"ref"):
        target=ref.get("target","")
        if target.startswith("#"):
            require(target[1:] in ids,"Candidate dictionary reference outside article inventory")
    return xml


def prepare_independent_delta(context, proposals):
    require(bool(proposals),"Empty independent unit cohort")
    events = context["independent_events"]+list(proposals)
    nav,obs,articles = context["nav"],context["observations"],context["articles"]
    result = reconcile(nav,obs,events,articles)
    files = archived_files(nav,obs,events,articles)
    previous = context["independent_archive"]
    require(all(files.get(name)==value for name,value in previous.items()),
            "Historical independent unit sidecar changed")
    assemble_complete(context,independent=result)
    delta = {name:value for name,value in files.items() if name not in previous}
    delta[LEDGER] = encode(events)
    return delta


def prepare_complete_delta(context, article_proposals, independent_proposals, reassessment_proposals=()):
    """Prepare a single candidate delta; cross-reference check on combined state.

    Article preparation is replayed in memory before independent assembly so
    a corrected article can reference a newly restored entry in the same cohort.
    """
    from scripts.stage_isbe_correction_revisions import LEDGER as CORRECTIONS, replay
    require(bool(article_proposals or independent_proposals or reassessment_proposals),"Empty candidate cohort")
    candidate = dict(context)
    delta = {}
    if article_proposals:
        delta.update(prepare_repository_delta(context,article_proposals))
        raw = delta[CORRECTIONS]
        events = parse_ledger(raw)
        states,_ = replay(context["articles"],context["inventory"],events,
                          context["nav"],context["observations"])
        candidate["states"] = states
    if article_proposals or reassessment_proposals:
        events = parse_ledger(delta[CORRECTIONS] if article_proposals else context["ledger"])
        reassessments = list(context.get("reassessments",[]))+list(reassessment_proposals)
        require(all(e["observation_count"]==len(context["observations"]) for e in reassessment_proposals),
                "New reassessment must bind current observation snapshot")
        evidence = effective_evidence(events,reassessments,context["nav"],context["observations"])
        candidate["stale_article_corrections"] = stale_ids(evidence,context["observations"])
        if reassessment_proposals:
            delta[REASSESSMENTS] = encode_reassessments(reassessments)
    if independent_proposals:
        delta.update(prepare_independent_delta(candidate,independent_proposals))
        candidate["independent"] = reconcile(context["nav"],context["observations"],
            context["independent_events"]+list(independent_proposals),context["articles"])
    xml = assemble_complete(candidate)
    return delta,xml
