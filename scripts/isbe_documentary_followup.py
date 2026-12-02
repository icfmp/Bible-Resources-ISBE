"""Reconcile previously approved fragment repairs and supplement OCR locators.

No fresh image inspection, manuscript modification, or editorial approval.
"""
import argparse
from collections import Counter
import json
from pathlib import Path

from scripts.isbe_documentary_seed_audit import load, audit, RECOVERY
from scripts.inventory_markdown_migration import SOURCE
from scripts.validate_translation_identity import XML_ID, read_body, sha256
from scripts.migrate_isbe_manuscripts import ORIGINAL_SHA

BINDING = Path("migration/HISTORICAL_EVIDENCE_BINDING.json")
VISUAL = Path("workspace/reviews/1915-article-wide-prose-review-v2.json")
DELTAS = (Path("workspace/reviews/1915-approved-low-overlap-prose-deltas-v1.json"),
          Path("workspace/reviews/1915-additional-exact-print-deltas-v1.json"))

def unique_node(article, ident):
    matches = [n for n in article.iter() if n.get(XML_ID) == ident]
    if len(matches) != 1:
        raise ValueError("Invalid unit identity: " + ident)
    return matches[0]

def compare_fragment(value, old, new):
    if not old or not new or old == new:
        raise ValueError("Invalid fragment pair")
    before, after = value.count(old), value.count(new)
    if old in new or new in old:
        status = "overlapping_strings_manual_review"
    elif before == 0 and after == 1:
        status = "exact_replacement_present"
    elif before == 1 and after == 0:
        status = "exact_old_reading_present"
    else:
        status = "ambiguous_or_different_reading"
    return {"old_occurrences": before, "new_occurrences": after, "status": status}

def build(root):
    binding = load(root / BINDING)
    if audit(root) != binding:
        raise ValueError("Prior binding receipt cannot be reproduced")
    _, body = read_body(root / SOURCE)
    articles = {a.get(XML_ID): a for a in body}
    bound = {r["article_id"]: r for r in binding["articles"]}
    by_key = {r["source_key"]: r for r in bound.values()}
    recovery = load(root / RECOVERY)
    visual = load(root / VISUAL)
    if visual["canonical_tei_sha256"] != ORIGINAL_SHA:
        raise ValueError("Visual evidence source drift")
    recoveries = {r["source_key"]: r for r in recovery["records"]}
    observed = {r["source_key"]: r for r in visual["entries"]}
    supplemental, queue, deltas = [], [], []
    for r in bound.values():
        key = r["source_key"]
        if r["historical_page_coverage"] == "no_current_extract":
            evidence = recoveries[key]
            if (r["index_status"] != "unlocated"
                or r["pdf_pages"] != [evidence["original_pdf_page_1_based"]]
                or r["original_pdf_sha256"] != evidence["source_pdf_sha256"]
                or r["legacy_paragraph_id"] != evidence["source_paragraph_xml_id"]):
                raise ValueError("Supplemental locator evidence mismatch")
            supplemental.append({
                "article_id": r["article_id"], "source_key": key,
                "clean_markdown_sha256": r["clean_markdown_sha256"],
                "volume": r["volume"], "pdf_pages": r["pdf_pages"],
                "printed_folio": evidence["printed_page"],
                "pdf_sha256": evidence["source_pdf_sha256"],
                "historical_image_sha256": evidence["rendered_image_sha256"],
                "historical_evidence_run": evidence["evidence_workflow_run"],
                "status": "historical_page_locator_not_new_boundary_verification",
                "machine_index_status_unchanged": r["index_status"],
                "whole_article_boundary_verified": False,
            })
        if r["category"] == "historical_exact_print_fidelity_rejected":
            evidence = observed[key]
            if (evidence["source_article_xml_id"] != r["article_id"]
                or evidence["pdf_sha256"] != r["original_pdf_sha256"]
                or evidence["pdf_page"] not in r["pdf_pages"]
                or evidence["original_nonlatin_script_visible_in_print"] is not True):
                raise ValueError("Historical visual evidence identity mismatch")
            missing = not r["comparison"]["current_visible_script_letter_counts"]
            # Exact historical quotations are preserved as research candidates;
            # they are not automatically substituted into the manuscript.
            observations = []
            text = "".join(articles[r["article_id"]].itertext())
            for obs in evidence.get("observations", []):
                if obs["classification"] == "original_script_omission":
                    observations.append({
                        "historical_observation": obs,
                        "current_exact_digital_span_occurrences": text.count(obs["digital_exact"]),
                        "current_exact_print_excerpt_occurrences": text.count(obs["print_excerpt"]),
                        "new_image_verified": False,
                        "change_authorized": False,
                    })
            queue.append({
                "article_id": r["article_id"], "source_key": key,
                "clean_markdown_sha256": r["clean_markdown_sha256"],
                "volume": r["volume"], "pdf_pages": r["pdf_pages"],
                "pdf_sha256": r["original_pdf_sha256"],
                "historical_first_page_image_sha256": evidence["page_image_sha256"],
                "historical_observations": evidence["review_note"],
                "exact_script_omission_candidates": observations,
                "priority": "missing_original_script" if missing else "partial_script_restoration_needs_review",
                "new_image_verified": False, "clean_documentary_verified": False,
            })
    for path in DELTAS:
        ledger = load(root / path)
        if ledger["canonical_tei_sha256"] != ORIGINAL_SHA:
            raise ValueError("Delta source drift")
        for i, d in enumerate(ledger["decisions"], 1):
            r = by_key[d["source_key"]]
            if (d["source_article_xml_id"] != r["article_id"]
                or d["original_pdf_sha256"] != r["original_pdf_sha256"]
                or d["approved_for_separate_1915_tei"] is not True):
                raise ValueError("Delta identity or scope mismatch")
            a = articles[r["article_id"]]
            unit = unique_node(a, d["source_unit_xml_id"])
            if d["operation"] == "replace_single_exact_xml_text_slot":
                owner = unique_node(unit, d["slot_owner_xml_id"])
                if d["slot_kind"] not in ("text", "tail"):
                    raise ValueError("Unexpected XML slot")
                value = getattr(owner, d["slot_kind"]) or ""
                new = d["printed_visible"]
            elif d["operation"] == "replace_text_span":
                value = "".join(unit.itertext())
                new = d["corrected_visible"]
            else:
                raise ValueError("Unexpected operation")
            deltas.append({"ledger": str(path), "decision_number": i,
                           "article_id": r["article_id"], "source_key": r["source_key"],
                           "clean_markdown_sha256": r["clean_markdown_sha256"],
                           "unit_id": d["source_unit_xml_id"],
                           "slot_owner_id": d.get("slot_owner_xml_id"),
                           "slot_kind": d.get("slot_kind"),
                           "old": d["original_visible"], "replacement": new,
                           **compare_fragment(value, d["original_visible"], new),
                           "new_editorial_approval": False})
    return {"schema": 1, "clean_tei_sha256": binding["clean_tei_sha256"],
            "input_sha256": {str(p): sha256(root/p) for p in (BINDING, RECOVERY, VISUAL, *DELTAS)},
            "counts": {"supplemental_historical_page_locators": len(supplemental),
                       "script_review_queue": dict(Counter(r["priority"] for r in queue)),
                       "exact_historical_script_omission_candidates": sum(len(r["exact_script_omission_candidates"]) for r in queue),
                       "fragment_reconciliation": dict(Counter(r["status"] for r in deltas)),
                       "new_visual_collations": 0, "new_documentary_clean_approvals": 0},
            "supplemental_locators": supplemental, "script_review_queue": queue,
            "fragment_reconciliation": deltas,
            "scope": "Historical evidence readback and exact current XML fragment presence only. No fresh image collation; no changes, no implied approval or publication."}

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path("."))
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    result = build(a.root)
    a.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True)+"\n", encoding="utf-8")
    print(json.dumps(result["counts"], sort_keys=True))

if __name__ == "__main__":
    main()
