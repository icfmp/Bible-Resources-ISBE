"""Bind historical review evidence to current clean manuscripts; no new collation."""
import argparse
from collections import Counter
import json
from pathlib import Path
import unicodedata

from scripts.inventory_markdown_migration import SOURCE
from scripts.migrate_isbe_manuscripts import ORIGINAL, ORIGINAL_SHA, record, reconstruct_english
from scripts.select_translation_pilot import SOURCE_COUNT, SOURCE_SHA256, stable_xml_fingerprint
from scripts.validate_translation_identity import XML_ID, TEI, entries, read_body, sha256

SEED = Path("migration/HISTORICAL_EVIDENCE_SEED.json")
INDEX = Path("witnesses/print/index.json")
RECEIPT = Path("migration/MANUSCRIPT_ROUNDTRIP.json")
RECOVERY = Path("workspace/reviews/1915-second-pass-visual-approval-v1.json")
REJECTION = Path("workspace/reviews/1915-all24-print-fidelity-disposition-v1.json")
CLEAN = Path("editions/en/classic")

def load(path):
    return json.loads(path.read_text(encoding="utf-8"))

def body_blocks(article):
    return ["".join(node.itertext()) for node in article
            if not (node.tag == TEI + "head" and node.get("type") == "index")]

def script_counts(article):
    text = "".join(article.itertext())
    counts = Counter()
    for ch in text:
        name = unicodedata.name(ch, "")
        for script in ("GREEK", "HEBREW", "ARABIC"):
            if name.startswith(script + " ") and unicodedata.category(ch).startswith("L"):
                counts[script.lower()] += 1
    return dict(counts)

def recovery_comparison(article, evidence):
    approved = (evidence["approved_blocks"] if evidence["kind"] == "prose"
                else [evidence["approved_printed_paragraph"]])
    actual = body_blocks(article)
    return {
        "approved_block_count": len(approved),
        "current_body_block_count": len(actual),
        "exact_visible_body_blocks_match": actual == approved,
        "differing_block_positions": [i+1 for i in range(max(len(actual), len(approved)))
                                      if i >= len(actual) or i >= len(approved)
                                      or actual[i] != approved[i]],
        "current_reference_count": sum(1 for _ in article.iter(TEI + "ref")),
        "historical_scope": "separate_TEI_visual_reading_only",
    }

def audit(root):
    if sha256(root / ORIGINAL) != ORIGINAL_SHA or sha256(root / SOURCE) != SOURCE_SHA256:
        raise ValueError("Pinned TEI source drift")
    _, orig = read_body(root / ORIGINAL)
    _, clean = read_body(root / SOURCE)
    canon = entries(orig)
    if len(canon) != SOURCE_COUNT or entries(clean) != canon:
        raise ValueError("Article identity mismatch")
    old_by_key = {key: a for (_, key), a in zip(canon, orig, strict=True)}
    new_by_key = {key: a for (_, key), a in zip(canon, clean, strict=True)}
    if len(old_by_key) != SOURCE_COUNT:
        raise ValueError("Duplicate source key")
    seed = load(root / SEED)
    index = load(root / INDEX)
    receipt = load(root / RECEIPT)
    if (seed["original_tei_sha256"] != ORIGINAL_SHA or seed["clean_tei_sha256"] != SOURCE_SHA256
            or index["source_sha256"] != SOURCE_SHA256 or index["original_tei_sha256"] != ORIGINAL_SHA
            or receipt["clean_source_sha256"] != SOURCE_SHA256):
        raise ValueError("Evidence source pin mismatch")
    locators = {r["article_id"]: r for r in index["articles"]}
    manifests = {r["article_id"]: r for r in receipt["articles"]}
    if list(locators) != [a for a, _ in canon] or list(manifests) != [a for a, _ in canon]:
        raise ValueError("Index or receipt inventory/order mismatch")
    recovery = load(root / RECOVERY)
    rejection = load(root / REJECTION)
    if recovery["canonical_source_sha256"] != ORIGINAL_SHA or rejection["canonical_tei_sha256"] != ORIGINAL_SHA:
        raise ValueError("Legacy review source drift")
    recovered = {r["source_key"]: r for r in recovery["records"]}
    rejected = {r["source_key"]: r for r in rejection["decisions"]}
    if set(recovered) & set(rejected) or set(recovered) | set(rejected) != {r["source_key"] for r in seed["entries"]}:
        raise ValueError("Seed review inventory mismatch")
    if len(seed["entries"]) != len(recovered) + len(rejected):
        raise ValueError("Duplicate seed")
    results = []
    for item in seed["entries"]:
        key = item["source_key"]
        old, new = old_by_key[key], new_by_key[key]
        ident = old.get(XML_ID)
        if new.get(XML_ID) != ident:
            raise ValueError("Article identity drift")
        path = root / CLEAN / (ident + ".md")
        md_hash = sha256(path)
        if manifests[ident]["source_key"] != key or manifests[ident]["clean_markdown_sha256"] != md_hash:
            raise ValueError("Clean manuscript differs from migration receipt")
        restored = reconstruct_english(new, record(new), path.read_text(encoding="utf-8"))
        locator = locators[ident]
        if locator["source_key"] != key or locator["volume"] != item["volume"]:
            raise ValueError("Witness article identity mismatch")
        witness = index["volumes"][item["volume"]]["witness"]
        if witness["pdf_sha256"] != item["original_pdf_sha256"] or any(
                not 1 <= p <= witness["pages"] for p in item["pdf_pages"]):
            raise ValueError("Witness page pin mismatch")
        extract = locator["extract"]
        coverage = ("no_current_extract" if extract is None else
                    "legacy_pages_inside_candidate" if all(extract["first_page"] <= p <= extract["last_page"]
                       for p in item["pdf_pages"]) else "legacy_pages_outside_candidate")
        row = dict(item, article_id=ident, clean_markdown_sha256=md_hash,
                   current_article_sha256=stable_xml_fingerprint(restored),
                   original_article_sha256=stable_xml_fingerprint(old),
                   index_status=locator["status"], index_extract=extract,
                   historical_page_coverage=coverage,
                   new_visual_collation=False, clean_documentary_verified=False,
                   change_authorized=False)
        if key in recovered:
            evidence = recovered[key]
            if (item["legacy_paragraph_id"] != evidence["source_paragraph_xml_id"]
                    or sum(n.get(XML_ID) == item["legacy_paragraph_id"] for n in old.iter()) != 1
                    or evidence["approved_for_separate_editorial_tei"] is not True
                    or item["category"] != "historical_reading_approved_for_separate_tei_only"):
                raise ValueError("Historical recovery identity/scope mismatch")
            row["comparison"] = recovery_comparison(restored, evidence)
        else:
            evidence = rejected[key]
            if (item["article_id"] != ident or evidence["source_article_xml_id"] != ident
                    or evidence["print_identical_fidelity"] is not False
                    or item["category"] != "historical_exact_print_fidelity_rejected"):
                raise ValueError("Historical rejection identity/scope mismatch")
            row["comparison"] = {
                "original_visible_script_letter_counts": script_counts(old),
                "current_visible_script_letter_counts": script_counts(restored),
                "current_visible_body_equals_original": body_blocks(restored) == body_blocks(old),
                "historical_rejection_not_a_current_fidelity_verdict": True,
                "requires_fresh_image_collation": True,
            }
        results.append(row)
    recovery_rows = [r for r in results if r["source_key"] in recovered]
    reject_rows = [r for r in results if r["source_key"] in rejected]
    counts = {"articles_bound": len(results),
              "historical_recoveries": len(recovery_rows),
              "recovery_exact_visible_body_matches": sum(r["comparison"]["exact_visible_body_blocks_match"] for r in recovery_rows),
              "historical_rejections": len(reject_rows),
              "rejection_cases_with_current_original_script_letters": sum(bool(r["comparison"]["current_visible_script_letter_counts"]) for r in reject_rows),
              "rejection_cases_current_body_equals_original": sum(r["comparison"]["current_visible_body_equals_original"] for r in reject_rows),
              "historical_page_coverage": dict(Counter(r["historical_page_coverage"] for r in results)),
              "new_documentary_clean_approvals": 0}
    return {"schema": 1, "original_tei_sha256": ORIGINAL_SHA, "clean_tei_sha256": SOURCE_SHA256,
            "input_sha256": {str(p): sha256(root / p) for p in (SEED, INDEX, RECEIPT, RECOVERY, REJECTION)},
            "counts": counts, "articles": results,
            "scope": "Exact current manuscript reconstruction and prior evidence comparison only; no new page-image review, no new editorial approval, no correction or publication."}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.root)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result["counts"], sort_keys=True))

if __name__ == "__main__":
    main()
