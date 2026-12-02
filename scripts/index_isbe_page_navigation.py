#!/usr/bin/env python3
"""Build a page-first research index from pinned provisional witness evidence.

No OCR locator, including an interval, constitutes a documentary approval.
Unassigned pages can contain articles, illustrations, front/back matter or
other material. The output is a disposable navigation cache, not a clean source.
"""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

PRINT = Path("witnesses/print")
STATUSES = {
    "provisional_consecutive_heading_interval",
    "heading_page_only_unresolved_extent",
    "unlocated",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_index(index, receipt):
    require(index["source_sha256"] == receipt["source_clean_tei_sha256"],
            "Source pin mismatch")
    require(index["known_scan_gap"] == receipt["known_missing_printed_folios"],
            "Witness gap mismatch")
    require(set(index["volumes"]) == set(receipt["volumes"]),
            "Volume inventory mismatch")
    volumes = {}
    for volume, source in receipt["volumes"].items():
        count = source["pages_total"]
        locators = source["page_locator"]
        require(count > 0 and set(locators) == {str(p) for p in range(1, count+1)},
                "Physical page coverage mismatch")
        require(index["volumes"][volume]["witness"]["pdf_sha256"] ==
                source["original_sha256"], "Original witness digest mismatch")
        pages = {}
        for page, locator in locators.items():
            first_last = Path(locator["file"]).stem
            try:
                first, last = (int(x) for x in first_last[1:].split("-"))
            except ValueError as exc:
                raise ValueError("Malformed locator") from exc
            origin = locator["origin"]
            prefix = PRINT / ("extracts" if origin == "existing" else "page-supplement")
            expected = prefix / f"v{volume}" / f"p{first:04d}-{last:04d}.pdf"
            require(origin in ("existing", "supplement") and
                    locator["file"] == str(expected) and
                    1 <= first <= int(page) <= last <= count and
                    locator["local_page"] == int(page)-first+1,
                    "Invalid physical page locator")
            pages[page] = {
                "locator": locator,
                "article_candidates": [],
                "printed_folio": None,
                "documentary_status": "not_reviewed",
                "non_article_status": "not_assessed",
            }
        volumes[volume] = {"original_sha256": source["original_sha256"], "pages": pages}
    articles = {}
    counts = Counter()
    for row in index["articles"]:
        ident, volume, status = row["article_id"], row["volume"], row["status"]
        require(ident not in articles and volume in volumes and status in STATUSES,
                "Invalid or duplicate article identity/status")
        require(not row["visual_boundary_verified"] and not row["documentary_clean_verified"],
                "Unexpected validated source row: separate review migration required")
        extract = row["extract"]
        page_refs = []
        whole_candidate = False
        gap_guard = bool(row.get("known_scan_gap_near_extract", False))
        if status == "unlocated":
            require(extract is None, "Unlocated article has an extract")
        else:
            require(extract is not None, "Located candidate lacks extract")
            first, last = extract["first_page"], extract["last_page"]
            whole = status == "provisional_consecutive_heading_interval"
            whole_candidate = extract["whole_article_candidate"]
            require(isinstance(whole_candidate, bool) and
                    whole_candidate == (whole and not gap_guard) and
                    (whole or first == last) and row["heading_candidate"]["page"] == first and
                    extract["file"] == f"v{volume}/p{first:04d}-{last:04d}.pdf" and
                    1 <= first <= last <= len(volumes[volume]["pages"]),
                    "Candidate range/status mismatch")
            page_refs = list(range(first, last+1))
        articles[ident] = {
            "source_key": row["source_key"], "volume": volume,
            "status": status, "candidate_pages": page_refs,
            "whole_article_candidate": whole_candidate,
            "known_scan_gap_near_extract": gap_guard,
            "visual_boundary_verified": False, "documentary_clean_verified": False,
        }
        for page in page_refs:
            volumes[volume]["pages"][str(page)]["article_candidates"].append(ident)
        counts[status] += 1
    require(len(articles) == index["articles_total"] == receipt["articles_total"] and
            dict(counts) == index["status_counts"] == receipt["article_status_counts"],
            "Article coverage mismatch")
    physical = sum(len(v["pages"]) for v in volumes.values())
    require(physical == receipt["physical_pages"], "Page total mismatch")
    links = 0
    unassigned = 0
    for volume, data in volumes.items():
        for page, row in data["pages"].items():
            candidates = row["article_candidates"]
            require(len(set(candidates)) == len(candidates), "Duplicate page candidate")
            for ident in candidates:
                require(articles[ident]["volume"] == volume and
                        int(page) in articles[ident]["candidate_pages"],
                        "Broken reverse link")
            links += len(candidates)
            if not candidates:
                unassigned += 1
            row["candidate_coverage"] = "has_candidates" if candidates else "unassigned"
    require(links == sum(len(a["candidate_pages"]) for a in articles.values()),
            "Bidirectional candidate coverage mismatch")
    return {
        "schema": 1, "source_sha256": index["source_sha256"],
        "known_missing_printed_folios": receipt["known_missing_printed_folios"],
        "scope": "Provisional navigation only; no visual comparison or editorial approval",
        "summary": {
            "physical_pages": physical, "articles": len(articles),
            "article_status_counts": dict(counts), "candidate_page_links": links,
            "whole_article_candidates": sum(a["whole_article_candidate"] for a in articles.values()),
            "gap_guarded_intervals": sum(a["status"] == "provisional_consecutive_heading_interval"
                                         and a["known_scan_gap_near_extract"] for a in articles.values()),
            "pages_without_article_candidates": unassigned,
            "printed_folios_verified": 0, "non_article_pages_assessed": 0,
            "documentary_pages_reviewed": 0, "documentary_clean_approvals": 0,
        },
        "volumes": volumes, "articles": articles,
        "non_article_material": {"status": "not_yet_indexed", "units": []},
        "publication_permitted": False,
    }


def build(root):
    index_path = root / PRINT / "index.json"
    receipt_path = root / PRINT / "page-supplement/RECEIPT.json"
    index, receipt = [json.loads(p.read_text(encoding="utf-8"))
                      for p in (index_path, receipt_path)]
    require(digest(index_path) == receipt["source_index_sha256"],
            "Pinned witness index drift")
    result = build_index(index, receipt)
    result["input_index_sha256"] = digest(index_path)
    result["input_page_receipt_sha256"] = digest(receipt_path)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = build(args.root)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(result, out, ensure_ascii=False, indent=2)
        out.write("\n")
    print(json.dumps(result["summary"], ensure_ascii=False))


if __name__ == "__main__":
    main()
