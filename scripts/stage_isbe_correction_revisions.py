#!/usr/bin/env python3
"""Replay same-structure correction revisions and prepare one complete Git tree delta.

No working-tree writes, ref updates, or editorial approval. The caller must
commit the complete returned delta together, with an expected-head lease.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

from scripts.export_tei_markdown_corpus import reassemble_nodes
from scripts.isbe_markdown_editorial import article_stats
from scripts.migrate_isbe_manuscripts import english_markdown, record
from scripts.prepare_isbe_clean_correction import digest, plan_correction, require
from scripts.select_translation_pilot import SOURCE_SHA256
from scripts.prepare_isbe_structural_correction import plan_structural_correction
from scripts.validate_isbe_documentary_pages import summarize


LEDGER = "editorial/corrections/revisions.jsonl"
HEADER = {"schema": 1, "kind": "same_structure_clean_correction_revisions",
          "baseline_source_sha256": SOURCE_SHA256}


def json_line(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def observation_digest(row):
    return digest(json_line(row))


def bind_evidence(proposal, nav, observations, *, active_only):
    """Check locator and explicit per-slot evidence, not truth of the reading."""
    summarize(nav, observations)
    by_id = {r["observation_id"]: r for r in observations}
    active = {(r["volume"], r["page"]): r["observation_id"] for r in observations}
    kind = proposal.get("kind", "text")
    require(kind in ("text","structural"), "Unknown correction kind")
    structural = kind == "structural"
    changes = ({c["change_id"]: c for c in proposal["structural_changes"]} if structural else
               {(c["node"], c["part"]): c for c in proposal["changes"]})
    covered = set()
    for e in proposal["evidence"]:
        row = by_id.get(e["observation_id"])
        require(row is not None, "Evidence observation not in documentary ledger")
        require(not active_only or active[(row["volume"], row["page"])] == e["observation_id"],
                "Evidence observation superseded")
        require(e["observation_sha256"] == observation_digest(row) and
                e["witness_sha256"] == row["original_sha256"],
                "Evidence observation or witness digest mismatch")
        folio = row["printed_folio"]
        label = folio["label"] if folio["status"] == "observed" else (
            "PDF " + row["volume"] + ":" + str(row["page"]))
        require(e["page_label"] == label, "Evidence page label mismatch")
        pos = e["region_index"]
        require(type(pos) is int and 0 <= pos < len(row["regions"]), "Unknown evidence region")
        region = row["regions"][pos]
        require(region["kind"] == "article" and region["unit_id"] == proposal["article_id"],
                "Evidence region not bound to corrected article")
        key = e["change_id"] if structural else (e["node"], e["part"])
        reading = e["reading"]
        require(key in changes and isinstance(reading,str) and reading.strip(),
                "Evidence reading not linked to declared change")
        if structural:
            # Deletions and markup-only corrections need an explicit printed
            # context/absence or structure attestation, not a guessed string.
            require(isinstance(e.get("comparison_notes"),str) and e["comparison_notes"].strip(),
                    "Structural evidence needs explicit comparison notes")
            record_after = changes[key]["after"]
            if e.get("reading_kind") == "literal":
                require(record_after is not None and any(reading in value for value in
                        [record_after["text"] or "",record_after["tail"] or "",
                         *record_after["attributes"].values()]), "Literal evidence not present in revised node")
            else:
                require(e.get("reading_kind") == "context", "Unknown structural evidence kind")
        else:
            require(reading in changes[key]["after"], "Evidence reading not linked to changed slot")
        covered.add(key)
    require(covered == set(changes), "Every changed source slot needs bound evidence")


def baseline_state(article, inventory, baseline_french):
    row = record(article)
    ident = row["article_id"]
    clean = english_markdown(article, row)
    require(inventory["article_id"] == ident and inventory["source_key"] == row["source_key"]
            and inventory["source_markdown_sha256"] == digest(clean),
            "Frozen article inventory mismatch")
    require(inventory["target_markdown_sha256"] ==
            (digest(baseline_french) if baseline_french is not None else None),
            "Frozen French presence/hash mismatch")
    return {"article": article, "clean": clean, "french": baseline_french,
            "progress": copy.deepcopy(inventory), "previous": None}


def make_revision(state, proposal, nav, observations, *, active_only):
    require(proposal["previous_correction_id"] == state["previous"], "Broken article revision chain")
    bind_evidence(proposal, nav, observations, active_only=active_only)
    builder = plan_structural_correction if proposal.get("kind") == "structural" else plan_correction
    bundle = builder(state["article"], state["clean"], state["french"], proposal)
    revised = reassemble_nodes(bundle["source_map"])
    receipt = bundle["receipt"]
    receipt["documentary_locator_binding_verified"] = True
    receipt["previous_correction_id"] = state["previous"]
    # Preserve the frozen inventory and all unrelated fields/legacy flags.
    progress = copy.deepcopy(state["progress"])
    progress.update(article_stats(revised, record(revised)),
                    source_markdown_sha256=receipt["source_markdown_sha256_after"],
                    target_markdown_sha256=receipt["french_markdown_sha256_after"],
                    structural_check="correction_candidate_verified" if state["french"] is not None else "not_started",
                    comparative_review=receipt["comparative_review"],
                    independent_editorial_review="stale_requires_review" if state["french"] is not None else "not_started",
                    last_correction_id=receipt["correction_id"])
    event = {"proposal": copy.deepcopy(proposal), "receipt": receipt,
             "progress": progress, "source_map_sha256": digest(json_line(bundle["source_map"]))}
    # Retain exact initial target bytes for replay without depending on shallow
    # Git history. Their digest is checked against the immutable inventory.
    if state["previous"] is None:
        event["baseline_french"] = state["french"]
    next_state = {"article": revised, "clean": bundle["clean_markdown"],
                  "french": bundle["french_markdown"], "progress": progress,
                  "previous": receipt["correction_id"], "map": bundle["source_map"]}
    return event, next_state


def replay(articles, inventory, events, nav, observations):
    """Reject altered receipts, duplicate IDs and stale before/after chains."""
    states, seen = {}, set()
    for event in events:
        proposal = event["proposal"]
        ident, cid = proposal["article_id"], proposal["correction_id"]
        require(ident in articles and ident in inventory and cid not in seen,
                "Unknown article or duplicate correction ID")
        if ident not in states:
            require("baseline_french" in event, "Missing first-revision French snapshot")
            states[ident] = baseline_state(articles[ident], inventory[ident], event["baseline_french"])
        expected, state = make_revision(states[ident], proposal, nav, observations, active_only=False)
        require(event == expected, "Stored correction receipt or progress does not replay exactly")
        states[ident] = state
        seen.add(cid)
    return states, seen


def parse_ledger(raw):
    lines = raw.splitlines()
    require(bool(lines), "Missing correction ledger header")
    header, *events = [json.loads(line) for line in lines]
    require(header == HEADER, "Wrong correction ledger baseline")
    require(raw == encode_ledger(events), "Noncanonical or truncated correction ledger")
    return events


def encode_ledger(events):
    return "".join(json_line(x) + "\n" for x in [HEADER, *events])


def paths(ident):
    # Stable canonical IDs are validated against the baseline inventory first.
    return ("editions/en/classic/" + ident + ".md",
            "editions/fr/" + ident + ".md",
            "editorial/corrections/maps/" + ident + ".json")


def verify_state_files(ident, state, read, *, check_french=True):
    en, fr, mapping = paths(ident)
    require(read(en) == state["clean"] and (not check_french or read(fr) == state["french"]),
            "Current manuscript bytes do not match replayed state")
    expected_map = json_line(state["map"]) + "\n" if state["previous"] is not None else None
    require(read(mapping) == expected_map, "Current revised source map differs")


def prepare_delta(articles, inventory, ledger_raw, nav, observations, proposals, read):
    """Return all required file contents, never perform a partial write.

    read(path) returns exact UTF-8 string or None if absent. inventory is
    the frozen baseline progress inventory; current states are derived by
    replaying the append-only ledger, not by overwriting legacy records.
    """
    events = parse_ledger(ledger_raw)
    states, seen = replay(articles, inventory, events, nav, observations)
    for ident, state in states.items():
        verify_state_files(ident, state, read)
    touched = set()
    require(bool(proposals), "Empty correction cohort")
    for proposal in proposals:
        ident, cid = proposal["article_id"], proposal["correction_id"]
        require(ident in articles and ident in inventory and cid not in seen,
                "Unknown article or duplicate correction ID")
        if ident not in states:
            _, fr, _ = paths(ident)
            states[ident] = baseline_state(articles[ident], inventory[ident], read(fr))
            verify_state_files(ident, states[ident], read)
        event, state = make_revision(states[ident], proposal, nav, observations, active_only=True)
        events.append(event)
        states[ident] = state
        touched.add(ident)
        seen.add(cid)
    files = {LEDGER: encode_ledger(events)}
    for ident in sorted(touched):
        en, fr, mapping = paths(ident)
        state = states[ident]
        files[en] = state["clean"]
        if state["french"] is not None:
            files[fr] = state["french"]
        files[mapping] = json_line(state["map"]) + "\n"
    return files
