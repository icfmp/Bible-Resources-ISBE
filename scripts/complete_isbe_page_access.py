#!/usr/bin/env python3
"""Complete page access without inventing article boundaries or editorial approvals."""
import argparse
import json
from pathlib import Path

import pymupdf

from scripts.isbe_pdf_witness import GAP, copy_and_verify, pinned, volume_witness, save
from scripts.validate_translation_identity import sha256

PRINT = Path("witnesses/print")
SUPPLEMENT = PRINT / "page-supplement"


def plan_pages(volume, page_count, existing, max_pages=8):
    if page_count < 1 or max_pages < 1:
        raise ValueError("Invalid page count or excerpt budget")
    pages, seen = {}, set()
    for item in sorted(existing, key=lambda x: (x["last_page"]-x["first_page"], x["file"])):
        first, last = item["first_page"], item["last_page"]
        name = f"v{volume}/p{first:04d}-{last:04d}.pdf"
        if item["file"] != name or name in seen or not 1 <= first <= last <= page_count:
            raise ValueError("Invalid existing excerpt inventory")
        seen.add(name)
        for page in range(first, last+1):
            pages.setdefault(page, {"file": str(PRINT / "extracts" / name),
                                    "local_page": page-first+1, "origin": "existing"})
    missing = [p for p in range(1, page_count+1) if p not in pages]
    ranges = []
    for p in missing:
        if (not ranges or p != ranges[-1][1]+1
                or p-ranges[-1][0] >= max_pages
                or (volume == GAP["volume"] and p == GAP["after_pdf_page"])):
            ranges.append([p, p])
        else:
            ranges[-1][1] = p
    for first, last in ranges:
        name = f"v{volume}/p{first:04d}-{last:04d}.pdf"
        for page in range(first, last+1):
            pages[page] = {"file": str(SUPPLEMENT / name),
                           "local_page": page-first+1, "origin": "supplement"}
    if set(pages) != set(range(1, page_count+1)):
        raise ValueError("Incomplete physical page coverage")
    return pages, ranges


def build(root, max_pages):
    ids, manifest = pinned(root)
    index_path = root / PRINT / "index.json"
    old_path = root / PRINT / "extracts/RECEIPT.json"
    original_path = root / PRINT / "original/RECEIPT.json"
    index, old, originals = [json.loads(p.read_text(encoding="utf-8"))
                             for p in (index_path, old_path, original_path)]
    if ([(a["article_id"], a["source_key"]) for a in index["articles"]] != ids
            or old["source_index_sha256"] != sha256(index_path)
            or old["original_receipt_sha256"] != sha256(original_path)
            or old["source_clean_tei_sha256"] != index["source_sha256"]
            or set(old["volumes"]) != set("12345")):
        raise ValueError("Pinned source/index/receipt mismatch")
    out = root / SUPPLEMENT
    if out.exists():
        raise ValueError("Refusing to overwrite research supplement")
    reports, all_existing, all_new, all_pages = {}, set(), [], 0
    for v in manifest["volumes"]:
        volume, count = v["volume"], v["pages"]
        pdf = root / PRINT / "original" / f"volume-{volume}.pdf"
        volume_witness(manifest, volume, pdf)
        matching = [f for f in originals["files"] if f["file"] == str(pdf.relative_to(root))]
        if len(matching) != 1 or matching[0]["sha256"] != sha256(pdf):
            raise ValueError("Original receipt mismatch")
        previous = old["volumes"][volume]
        if previous["page_geometry_raster_and_text_equal"] is not True:
            raise ValueError("Previous excerpt verification absent")
        for item in previous["extracts"]:
            path = root / PRINT / "extracts" / item["file"]
            if path in all_existing or sha256(path) != item["sha256"]:
                raise ValueError("Existing excerpt drift")
            all_existing.add(path)
        pages, ranges = plan_pages(volume, count, previous["extracts"], max_pages)
        missing = [p for first, last in ranges for p in range(first, last+1)]
        if missing != previous["unassigned_pdf_pages"]:
            raise ValueError("Previous uncovered-page receipt differs")
        created = []
        cache = {}
        with pymupdf.open(pdf) as source:
            for first, last in ranges:
                path = out / f"v{volume}/p{first:04d}-{last:04d}.pdf"
                copy_and_verify(source, first, last, path, cache)
                entry = {"file": str(path.relative_to(root)), "first_page": first,
                         "last_page": last, "sha256": sha256(path), "bytes": path.stat().st_size}
                if not 0 < entry["bytes"] < 100*1024**2:
                    raise ValueError("Git file size limit")
                created.append(entry)
        if set(cache) != {p-1 for p in missing}:
            raise ValueError("Supplement page verification incomplete")
        all_new.extend(created)
        all_pages += count
        reports[volume] = {"original_sha256": v["pdf_sha256"], "pages_total": count,
                           "previously_covered_pages": count-len(missing),
                           "supplement_pages": len(missing), "supplement_extracts": created,
                           "page_locator": pages}
    if all_existing != set((root / PRINT / "extracts").rglob("*.pdf")):
        raise ValueError("Unregistered existing extract")
    if len(all_existing) != old["unique_extract_files"]:
        raise ValueError("Existing extract count differs")
    if sum(f["bytes"] for f in all_new) > 400*1024**2:
        raise ValueError("Supplement exceeds 400 MiB research storage cap")
    result = {"schema": 1, "scope": "Physical page access only; no visual boundary or documentary approval",
              "source_index_sha256": sha256(index_path), "previous_extract_receipt_sha256": sha256(old_path),
              "original_receipt_sha256": sha256(original_path),
              "source_clean_tei_sha256": index["source_sha256"], "articles_total": len(ids),
              "article_status_counts": index["status_counts"], "physical_pages": all_pages,
              "supplement_pages": sum(v["supplement_pages"] for v in reports.values()),
              "supplement_extracts": len(all_new), "supplement_bytes": sum(f["bytes"] for f in all_new),
              "known_missing_printed_folios": GAP,
              "volumes": reports, "new_documentary_approvals": 0, "module_publication_permitted": False}
    save(out / "RECEIPT.json", result)
    print(json.dumps({k:v for k,v in result.items() if k != "volumes"}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--max-pages", type=int, default=8)
    args = parser.parse_args()
    build(args.root, args.max_pages)
