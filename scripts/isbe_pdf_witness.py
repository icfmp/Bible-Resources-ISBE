#!/usr/bin/env python3
"""Index and verify whole-page research extracts of SHA-pinned ISBE witnesses.

OCR locators are provisional. Neither an exact PDF page copy nor a candidate
heading establishes historical textual fidelity. PDF bytes stay local.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

import pymupdf

from scripts.audit_1915_article_ocr_word_counts import (
    assess, bbox_lines, tei_entries, unique_print_headings,
)
from scripts.guard_1915_print_headword_interleaving import guard_interleaved_headings
from scripts.inventory_markdown_migration import SOURCE
from scripts.migrate_isbe_manuscripts import ORIGINAL, ORIGINAL_SHA
from scripts.select_translation_pilot import SOURCE_COUNT, SOURCE_SHA256
from scripts.validate_translation_identity import entries, read_body, sha256

MANIFEST = Path("workspace/witnesses/print/1915-volume-witnesses.json")
GAP = {"volume": "5", "before_pdf_page": 78, "after_pdf_page": 79,
       "missing_printed_folios": [2887, 2888],
       "evidence": "docs/1915-print-pagination-audit.md"}


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def pinned(root):
    if sha256(root / SOURCE) != SOURCE_SHA256 or sha256(root / ORIGINAL) != ORIGINAL_SHA:
        raise ValueError("Original or clean TEI source drift")
    _, original = read_body(root / ORIGINAL)
    _, clean = read_body(root / SOURCE)
    index = entries(original)
    if len(index) != SOURCE_COUNT or entries(clean) != index:
        raise ValueError("Original/clean article identity mismatch")
    manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    if (manifest["canonical_tei_sha256"] != ORIGINAL_SHA or
            sorted(v["volume"] for v in manifest["volumes"]) != list("12345")):
        raise ValueError("Unexpected historical manifest")
    return index, manifest


def volume_witness(manifest, volume, pdf):
    witness, = [v for v in manifest["volumes"] if v["volume"] == volume]
    if sha256(pdf) != witness["pdf_sha256"]:
        raise ValueError("Original scan SHA-256 drift")
    with pymupdf.open(pdf) as doc:
        if len(doc) != witness["pages"]:
            raise ValueError("Original scan page count drift")
    return witness


def locate_rows(lines, source_entries, accepted, reports, volume, page_count):
    """Use only the guarded consecutive-heading intervals, never guess endings.

    A single heading can identify a research page but not a whole article.
    Missing/ambiguous headings have no extract. A neighboring heading's page
    is deliberately included, even if the previous article ends earlier.
    """
    if len(source_entries) != len(reports):
        raise ValueError("Article/report inventory mismatch")
    rows = []
    for i, (entry, report) in enumerate(zip(source_entries, reports, strict=True)):
        if (entry["article_xml_id"], entry["key"]) != (report["article_xml_id"], report["article_key"]):
            raise ValueError("Article identity mismatch")
        start, stop = accepted.get(i), accepted.get(i + 1)
        first, last = report["ocr_start_pdf_page"], report["ocr_end_pdf_page"]
        locator = None if start is None else {k: lines[start][k] for k in ("page", "column", "y")}
        following = None if stop is None else {k: lines[stop][k] for k in ("page", "column", "y")}
        if first is not None and last is not None:
            if start is None or stop is None or not start < stop or (first, last) != (locator["page"], following["page"]):
                raise ValueError("Guarded OCR interval disagrees with heading positions")
            status = "provisional_consecutive_heading_interval"
        elif first is not None or last is not None:
            raise ValueError("Incomplete guarded interval")
        elif locator is not None:
            first = last = locator["page"]
            status = "heading_page_only_unresolved_extent"
        else:
            status = "unlocated"
        if first is not None and not 1 <= first <= last <= page_count:
            raise ValueError("Out-of-range PDF locator")
        gap = volume == GAP["volume"] and first is not None and first <= GAP["after_pdf_page"] and last >= GAP["before_pdf_page"]
        extract = None if first is None else {
            "first_page": first, "last_page": last,
            "file": f"v{volume}/p{first:04d}-{last:04d}.pdf",
            "whole_article_candidate": status == "provisional_consecutive_heading_interval" and not gap,
        }
        rows.append({
            "article_id": entry["article_xml_id"], "source_key": entry["key"],
            "volume": volume, "status": status, "ocr_status": report["status"],
            "heading_candidate": locator, "next_digital_heading_candidate": following,
            "intervening_heading_candidates": report.get("intervening_print_heading_candidates", []),
            "extract": extract, "known_scan_gap_near_extract": gap,
            "visual_boundary_verified": False, "documentary_clean_verified": False,
        })
    return rows


def page_fingerprint(page):
    pix = page.get_pixmap(matrix=pymupdf.Matrix(1, 1), alpha=False)
    return (tuple(page.rect), tuple(page.mediabox), tuple(page.cropbox),
            page.rotation, pix.width, pix.height,
            hashlib.sha256(pix.samples).hexdigest(),
            hashlib.sha256(page.get_text().encode("utf-8")).hexdigest())


def copy_and_verify(src, first, last, destination, cache):
    if not 1 <= first <= last <= len(src):
        raise ValueError("Invalid source page range")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise FileExistsError(destination)
    with pymupdf.open() as dst:
        dst.insert_pdf(src, from_page=first - 1, to_page=last - 1)
        dst.save(destination, garbage=0, deflate=False)
    with pymupdf.open(destination) as dst:
        if len(dst) != last - first + 1:
            raise ValueError("Extract page count changed")
        for i, page_no in enumerate(range(first - 1, last)):
            if page_no not in cache:
                cache[page_no] = page_fingerprint(src[page_no])
            if page_fingerprint(dst[i]) != cache[page_no]:
                raise ValueError(f"PDF page geometry/raster/text mismatch: {destination}/{i+1}")


def extracts(pdf, rows, out=None):
    """Deduplicate identical page intervals; verify every extracted page."""
    ranges = {}
    for row in rows:
        item = row["extract"]
        if item is None:
            continue
        key = item["file"]
        pair = (item["first_page"], item["last_page"])
        expected = f"v{row['volume']}/p{pair[0]:04d}-{pair[1]:04d}.pdf"
        if key != expected or (key in ranges and ranges[key] != pair):
            raise ValueError("Invalid shared excerpt identity")
        ranges[key] = pair
    cache, total, verified = {}, 0, []
    with tempfile.TemporaryDirectory(prefix="isbe-witness-") as tmp, pymupdf.open(pdf) as src:
        for key, (first, last) in sorted(ranges.items()):
            dest = Path(tmp) / key if out is None else out / key
            copy_and_verify(src, first, last, dest, cache)
            verified.append({"file": key, "first_page": first, "last_page": last,
                             "sha256": sha256(dest)})
            total += last - first + 1
            if out is None:
                dest.unlink()
        all_pages = set(range(1, len(src) + 1))
    uncovered = sorted(all_pages - {i + 1 for i in cache})
    return {"unique_extracts": len(ranges), "excerpt_pages_verified": total,
            "unique_source_pages_verified": len(cache), "unassigned_pdf_pages": uncovered,
            "render_dpi": 72, "page_geometry_raster_and_text_equal": True,
            "extracts": verified, "pdf_bytes_published": False}


def build(root, pdf, volume, report, output=None):
    _, manifest = pinned(root)
    witness = volume_witness(manifest, volume, pdf)
    source_entries = tei_entries(root / ORIGINAL, volume, manifest)
    with tempfile.TemporaryDirectory(prefix="isbe-bbox-") as tmp:
        bbox = Path(tmp) / "pages.xhtml"
        subprocess.run(["pdftotext", "-bbox-layout", str(pdf), str(bbox)],
                       check=True, timeout=300)
        lines = bbox_lines(bbox, witness["pages"])
    accepted, diagnostics = unique_print_headings(lines, source_entries)
    reports, _ = assess(lines, source_entries, accepted)
    reports, barriers = guard_interleaved_headings(lines, source_entries, accepted, reports)
    rows = locate_rows(lines, source_entries, accepted, reports, volume, witness["pages"])
    verification = extracts(pdf, rows, output)
    data = {"schema": 1, "volume": volume, "source_sha256": SOURCE_SHA256,
            "original_tei_sha256": ORIGINAL_SHA, "witness": witness,
            "bibliographic_citation": manifest["bibliographic_citation"],
            "redistribution_rights": "not_cleared_research_only",
            "page_numbering": "1-based original PDF page index",
            "printed_folio_mapping": "not_inferred_from_ocr",
            "known_scan_gap": GAP if volume == "5" else None,
            "heading_diagnostics": diagnostics, "guarded_intervals": barriers,
            "status_counts": dict(Counter(r["status"] for r in rows)),
            "articles": rows, "verification": verification,
            "publication_permitted": False}
    save(report, data)
    print(json.dumps({"volume": volume, "articles": len(rows),
                      "status_counts": data["status_counts"],
                      **{k: v for k, v in verification.items() if k not in ("extracts", "unassigned_pdf_pages")}}))


def merge(root, reports, output):
    index, manifest = pinned(root)
    by_volume = {}
    rows = {}
    for path in reports:
        data = json.loads(path.read_text(encoding="utf-8"))
        volume = data["volume"]
        witness, = [v for v in manifest["volumes"] if v["volume"] == volume]
        if (volume in by_volume or data["witness"] != witness or
                data["source_sha256"] != SOURCE_SHA256 or data["original_tei_sha256"] != ORIGINAL_SHA or
                data["publication_permitted"] is not False or
                data["redistribution_rights"] != "not_cleared_research_only"):
            raise ValueError("Unpinned or duplicated witness report")
        receipt = data["verification"]
        if receipt["page_geometry_raster_and_text_equal"] is not True or receipt["pdf_bytes_published"] is not False:
            raise ValueError("Unverified extract receipt")
        expected_ranges = {r["extract"]["file"]: (r["extract"]["first_page"], r["extract"]["last_page"])
                           for r in data["articles"] if r["extract"] is not None}
        actual_ranges = {e["file"]: (e["first_page"], e["last_page"]) for e in receipt["extracts"]}
        if (expected_ranges != actual_ranges or len(actual_ranges) != len(receipt["extracts"])
                or len(actual_ranges) != receipt["unique_extracts"]
                or sum(b-a+1 for a,b in actual_ranges.values()) != receipt["excerpt_pages_verified"]):
            raise ValueError("Extract receipt inventory differs")
        for row in data["articles"]:
            ident = row["article_id"]
            if ident in rows or row["volume"] != volume or row["visual_boundary_verified"] or row["documentary_clean_verified"]:
                raise ValueError("Duplicate or overclaimed witness article")
            rows[ident] = row
        by_volume[volume] = {k: v for k, v in data.items() if k != "articles"}
    if set(by_volume) != set("12345") or set(rows) != {i for i, _ in index}:
        raise ValueError("Incomplete five-volume article index")
    ordered = [rows[i] for i, key in index]
    if [(r["article_id"], r["source_key"]) for r in ordered] != index:
        raise ValueError("Canonical article keys differ")
    result = {"schema": 1, "source_sha256": SOURCE_SHA256, "original_tei_sha256": ORIGINAL_SHA,
              "articles_total": len(ordered), "status_counts": dict(Counter(r["status"] for r in ordered)),
              "visual_boundaries_verified": 0, "documentary_clean_verified": 0,
              "known_scan_gap": GAP, "volumes": by_volume, "articles": ordered,
              "non_article_material": "not_yet_indexed_unassigned_pages_retained_per_volume",
              "redistribution_rights": "not_cleared_research_only",
              "publication_permitted": False}
    save(output, result)
    print(json.dumps({k: result[k] for k in ("articles_total", "status_counts", "visual_boundaries_verified", "documentary_clean_verified")}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("volume")
    one.add_argument("--pdf", type=Path, required=True)
    one.add_argument("--volume", choices=list("12345"), required=True)
    one.add_argument("--report", type=Path, required=True)
    one.add_argument("--extract-dir", type=Path, help="Local private research directory; never commit PDF bytes")
    all_volumes = sub.add_parser("merge")
    all_volumes.add_argument("--reports", type=Path, nargs=5, required=True)
    all_volumes.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "volume":
        build(args.root, args.pdf, args.volume, args.report, args.extract_dir)
    else:
        merge(args.root, args.reports, args.output)


if __name__ == "__main__":
    main()
