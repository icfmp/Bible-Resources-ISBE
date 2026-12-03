"""Append-only reassessment of superseded article correction evidence."""
from __future__ import annotations

import copy
import json

from scripts.prepare_isbe_clean_correction import digest, nonempty, require
from scripts.select_translation_pilot import SOURCE_SHA256
from scripts.stage_isbe_correction_revisions import bind_evidence, json_line

LEDGER = "editorial/corrections/evidence-reassessments.jsonl"
HEADER = {"schema":1,"kind":"article_correction_evidence_reassessments",
          "baseline_source_sha256":SOURCE_SHA256}


def encode(events):
    return "".join(json_line(x)+"\n" for x in [HEADER,*events])


def decode(raw):
    require(isinstance(raw,str) and bool(raw),"Missing reassessment ledger")
    header,*events=[json.loads(line) for line in raw.splitlines()]
    require(header==HEADER and raw==encode(events),"Invalid reassessment ledger")
    return events


def effective_evidence(corrections, reassessments, nav, observations):
    """Revalidate all historical reaffirmations; return effective evidence.

    A reaffirmation attaches new evidence to the exact original correction,
    not new source text or an editorial approval. Conflicting readings remain
    blocked until explicitly corrected and adjudicated.
    """
    by_id={e["receipt"]["correction_id"]:e for e in corrections}
    require(len(by_id)==len(corrections),"Duplicate correction ID")
    position={r["observation_id"]:i for i,r in enumerate(observations)}
    active={}
    seen=set()
    for event in reassessments:
        cid=event["correction_id"]
        eid=event["event_id"]
        require(cid in by_id and nonempty(eid) and eid not in seen and
                event["supersedes"]==(active[cid]["event_id"] if cid in active else None),
                "Unknown correction or broken reassessment chain")
        original=by_id[cid]
        require(event["correction_event_sha256"]==digest(json_line(original)) and
                event["article_id"]==original["proposal"]["article_id"],
                "Reassessment not bound to exact correction")
        require(event["decision"]=="reaffirm_same_correction" and
                nonempty(event["comparison_notes"]) and nonempty(event["reviewer"]) and
                event["editorial_approval"] is False,
                "Explicit non-approval reaffirmation required")
        refs=event["evidence"]
        require(bool(refs) and all(e["observation_id"] in position for e in refs),
                "Unknown reassessment evidence")
        # A recorded snapshot establishes which observations were active at
        # review; do not infer it from the newest referenced page alone.
        cutoff=event["observation_count"]
        require(type(cutoff) is int and 0<cutoff<=len(observations) and
                event["observation_prefix_sha256"]==digest("".join(
                    json_line(r)+"\n" for r in observations[:cutoff])),
                "Reassessment observation snapshot mismatch")
        if cid in active:
            require(cutoff>=active[cid]["observation_count"],"Reassessment time regressed")
        proposal=copy.deepcopy(original["proposal"])
        proposal["evidence"]=refs
        bind_evidence(proposal,nav,observations[:cutoff],active_only=True)
        active[cid]=event
        seen.add(eid)
    return {cid:active[cid]["evidence"] if cid in active else e["proposal"]["evidence"]
            for cid,e in by_id.items()}


def stale_ids(evidence,observations):
    active={(r["volume"],r["page"]):r["observation_id"] for r in observations}
    ids=set(active.values())
    return sorted(cid for cid,refs in evidence.items()
                  if any(e["observation_id"] not in ids for e in refs))
