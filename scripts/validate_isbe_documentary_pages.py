#!/usr/bin/env python3
"""Validate durable page observations without certifying source text."""
import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from scripts.index_isbe_page_navigation import build, require

LEDGER = Path("editorial/documentary/pages.jsonl")
RECEIPT = Path("witnesses/print/page-supplement/RECEIPT.json")
KINDS = {"article", "non_article", "printed_only", "unresolved"}


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def validate_record(row, nav):
    v, p = row["volume"], row["page"]
    require(v in nav["volumes"] and type(p) is int and
            str(p) in nav["volumes"][v]["pages"], "Unknown physical page")
    witness = nav["volumes"][v]
    require(row["original_sha256"] == witness["original_sha256"] and
            row["locator"] == witness["pages"][str(p)]["locator"],
            "Stale physical witness binding")
    require(all(nonempty(row[k]) for k in ("observation_id", "observer", "inspection_notes")),
            "Missing observation attribution or evidence")
    extent = row["review_extent"]
    require(extent in ("partial", "whole_page"), "Invalid review extent")
    folio = row["printed_folio"]
    require(folio["status"] in ("observed", "absent", "uncertain") and nonempty(folio["notes"]),
            "Invalid folio observation")
    require(nonempty(folio["label"]) if folio["status"] == "observed" else folio["label"] is None,
            "Printed folio must be explicitly observed")
    regions = row["regions"]
    require(isinstance(regions, list), "Missing ordered regions")
    require(extent != "whole_page" or nonempty(row.get("coverage_notes")),
            "Whole-page inspection requires coverage attestation")
    require(extent != "whole_page" or regions or row.get("blank_page") is True,
            "Empty whole-page observation must declare blank page")
    require(not row.get("blank_page") or (extent == "whole_page" and not regions),
            "Blank page claim conflicts with regions")
    for region in regions:
        kind, ident = region["kind"], region["unit_id"]
        require(kind in KINDS and nonempty(region["label"]) and nonempty(region["notes"]),
                "Invalid region classification or evidence")
        box = region["bbox"]
        require(isinstance(box, list) and len(box) == 4 and
                all(type(n) in (int, float) and 0 <= n <= 1 for n in box) and
                box[0] < box[2] and box[1] < box[3], "Invalid normalized rectangle")
        require(type(region["starts"]) is bool and type(region["ends"]) is bool,
                "Explicit boundary flags required")
        if kind == "article":
            require(ident in nav["articles"] and nav["articles"][ident]["volume"] == v,
                    "Unknown article identity or wrong volume")
        elif kind == "unresolved":
            require(ident is None and not region["starts"] and not region["ends"],
                    "Unresolved region cannot certify unit boundaries")
        else:
            require(isinstance(ident, str) and
                    re.fullmatch(kind + r":[a-z0-9][a-z0-9._-]*", ident),
                    "Stable non-article/printed-only identity required")
    return v, p


def summarize(nav, records):
    seen, latest = set(), {}
    for row in records:
        key = validate_record(row, nav)
        ident = row["observation_id"]
        require(ident not in seen and row["supersedes"] ==
                (latest[key]["observation_id"] if key in latest else None),
                "Duplicate observation or stale page revision")
        seen.add(ident)
        latest[key] = row
    units, kinds, counts = defaultdict(list), {}, Counter()
    for (v, p), row in sorted(latest.items()):
        counts[row["review_extent"]] += 1
        counts["printed_folios_observed"] += row["printed_folio"]["status"] == "observed"
        counts["pages_with_unresolved_regions"] += any(r["kind"] == "unresolved" for r in row["regions"])
        for pos, region in enumerate(row["regions"]):
            if region["kind"] == "unresolved":
                continue
            ident = region["unit_id"]
            require(ident not in kinds or kinds[ident] == region["kind"], "Conflicting unit kinds")
            kinds[ident] = region["kind"]
            units[ident].append((v, p, pos, region))
    non_article_pages = {key for key, row in latest.items()
                         if row["review_extent"] == "whole_page"
                         and (row.get("blank_page") or (row["regions"] and
                              all(r["kind"] == "non_article" for r in row["regions"])))}
    boundaries = {}
    gap = nav["known_missing_printed_folios"]
    for ident, fragments in units.items():
        starts = [i for i,f in enumerate(fragments) if f[3]["starts"]]
        ends = [i for i,f in enumerate(fragments) if f[3]["ends"]]
        require(not starts or starts == [0], "Conflicting start boundaries")
        require(not ends or ends == [len(fragments)-1], "Conflicting end boundaries")
        pages = sorted({(f[0], f[1]) for f in fragments})
        v, first = pages[0]
        last_v, last = pages[-1]
        covered_span = set(pages) | non_article_pages
        contiguous = v == last_v and all((v,p) in covered_span for p in range(first,last+1))
        reviewed = all(latest[p]["review_extent"] == "whole_page" for p in pages)
        unresolved = any(any(r["kind"] == "unresolved" for r in latest[p]["regions"]) for p in pages)
        crosses = bool(gap and v == last_v == gap["volume"] and
                       first <= gap["before_pdf_page"] and last >= gap["after_pdf_page"])
        complete = bool(starts and ends and contiguous and reviewed and not unresolved and not crosses)
        boundaries[ident] = {"kind": kinds[ident], "pages": pages,
                             "start_observed": bool(starts), "end_observed": bool(ends),
                             "crosses_known_scan_gap": crosses,
                             "boundary_status": "complete_observed" if complete else "incomplete_or_unresolved"}
    return {"scope": "Recorded visual observations; not semantic or independent approval",
            "physical_pages": nav["summary"]["physical_pages"],
            "observations": len(records), "pages_observed": len(latest),
            "pages_not_observed": nav["summary"]["physical_pages"]-len(latest),
            "whole_pages_reviewed": counts["whole_page"], "partial_pages_reviewed": counts["partial"],
            "printed_folios_observed": counts["printed_folios_observed"],
            "pages_with_unresolved_regions": counts["pages_with_unresolved_regions"],
            "unit_counts": dict(Counter(kinds.values())),
            "article_boundaries_complete_observed": sum(
                b["kind"] == "article" and b["boundary_status"] == "complete_observed"
                for b in boundaries.values()),
            "units": boundaries, "documentary_clean_approvals": 0,
            "known_missing_printed_folios": gap, "publication_permitted": False}


def load_ledger(root, ledger_bytes=None):
    nav = build(root)
    data = (root / RECEIPT).read_bytes()
    blob = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
    if ledger_bytes is None:
        ledger_bytes = (root / LEDGER).read_bytes()
    lines = ledger_bytes.decode("utf-8").splitlines()
    require(bool(lines), "Missing ledger header")
    header, *records = [json.loads(line) for line in lines]
    expected = {"schema": 1, "kind": "visual_page_observations",
                "source_sha256": nav["source_sha256"],
                "input_index_sha256": nav["input_index_sha256"],
                "page_receipt_git_blob": blob}
    require(header == expected, "Ledger header/source pin mismatch")
    return summarize(nav, records)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    result = load_ledger(args.root)
    if args.report:
        with args.report.open("x", encoding="utf-8") as out:
            json.dump(result, out, ensure_ascii=False, indent=2)
            out.write("\n")
    print(json.dumps({k:v for k,v in result.items() if k != "units"}))


if __name__ == "__main__":
    main()
