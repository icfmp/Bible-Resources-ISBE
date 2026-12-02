#!/usr/bin/env python3
"""Lossless manuscript migration from the frozen ISBE source and French patches.

The original and cleaned XML remain immutable structural templates. This
migration does not infer a comparison pass, change a translation, or approve
an article. All original review records and patches remain in place.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
import tempfile
from xml.etree import ElementTree as ET

from scripts.apply_translation_batches import load_patches
from scripts.apply_translation_pilot import preserve_immutable, text_units
from scripts.export_tei_markdown_corpus import original_markdown, original_nodes, reassemble_nodes
from scripts.inventory_markdown_migration import BASELINE, FR, PILOT, PROGRESS, SOURCE
from scripts.isbe_translation_jsonl import render, slots
from scripts.markdown_translation_bridge import compile_loaded_draft, read_block_targets
from scripts.select_translation_pilot import SOURCE_COUNT, SOURCE_SHA256, stable_xml_fingerprint
from scripts.translation_markdown_layout import HEADER, HEADER_END, build_blocks, metadata, read_draft
from scripts.validate_translation_identity import XML_ID, TEI, entries, read_body, sha256

ORIGINAL = Path("workspace/witnesses/crosswire-2.2/ISBE.xml")
ORIGINAL_SHA = "a54c060420518db1c15bbf54264ed3652ec45e62f93c9af106c44d101add5e25"


def write_bytes(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(value)
    return hashlib.sha256(value).hexdigest()


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def record(article, *, source_sha=SOURCE_SHA256):
    return {
        "article_id": article.get(XML_ID), "source_key": article.get("n"),
        "source_sha256": source_sha,
        "source_article_sha256": stable_xml_fingerprint(article),
        "blocks": [[b["id"], b["prefix"],
                    [v if k == "marker" else list(v) for k, v in b["parts"]]]
                   for b in build_blocks(article)],
    }


def english_markdown(article, row):
    values = [p[2] for p in slots(row)]
    raw = render(row, values)
    _, blocks = read_draft(raw)
    head = metadata(row, source_sha=row["source_sha256"])
    head.update(language="en", status="clean_reference")
    return HEADER + json.dumps(head, ensure_ascii=False, sort_keys=True) + HEADER_END + raw.split(HEADER_END, 1)[1]


def reconstruct_english(article, row, markdown):
    head, rendered = read_draft(markdown)
    expected = metadata(row, source_sha=row["source_sha256"])
    expected.update(language="en", status="clean_reference")
    if head != expected:
        raise ValueError("Clean source metadata changed")
    targets = read_block_targets(build_blocks(article), rendered)
    originals = {(n, part): value for n, node, part, value in text_units(article)
                 if not preserve_immutable(node, part)}
    if targets != originals:
        raise ValueError("Clean English source editable text changed or omitted")
    reconstructed = copy.deepcopy(article)
    nodes = list(reconstructed.iter())
    for (number, part), value in targets.items():
        setattr(nodes[number], part, value)
    if stable_xml_fingerprint(reconstructed) != row["source_article_sha256"]:
        raise ValueError("Clean English manuscript roundtrip changed article")
    return reconstructed


def migrated_french(article, row, legacy, existing=None, *, migration_flags=None):
    if any(legacy.get(key) != row[key] for key in
           ("article_id", "source_key", "source_article_sha256")):
        raise ValueError("Legacy translation identity mismatch")
    units = {(u["node"], u["part"]): u for u in legacy["units"]}
    if len(units) != len(legacy["units"]):
        raise ValueError("Duplicate legacy unit")
    expected = {(p[0], p[1]): p[2] for p in slots(row)}
    if set(expected) != set(units) or any(units[key]["source"] != value
                                         for key, value in expected.items()):
        raise ValueError("Legacy translation slot inventory differs")
    # A historical patch could label identical source/target text as
    # translated. Retain the exact words, but do not infer an editorial
    # justification. Only legacy conversion may annotate this condition.
    expected_units = copy.deepcopy(units)
    changes = []
    if existing is None:
        reasons = {f"{u['node']}:{u['part']}": u["reason"]
                   for u in units.values() if u["action"] == "preserve"}
        for ident, unit in expected_units.items():
            if unit["action"] == "translate" and unit["source"] == unit["target"]:
                if migration_flags is None:
                    raise ValueError("Legacy unchanged translation needs explicit migration ledger")
                if "reason" in unit:
                    raise ValueError("Unexpected reason in legacy translate action")
                reason = ("Unchanged legacy target retained without editorial approval; "
                          "verify against source during comparative review.")
                reasons[f"{ident[0]}:{ident[1]}"] = reason
                changes.append({"node": ident[0], "part": ident[1],
                                "legacy_action": "translate",
                                "migration_action": "preserve",
                                "reason": reason,
                                "text_sha256": hashlib.sha256(unit["target"].encode("utf-8")).hexdigest(),
                                "editorial_review_required": True})
                unit.update(action="preserve", reason=reason)
        markdown = render(row, [units[(p[0], p[1])]["target"] for p in slots(row)], reasons)
    else:
        markdown = existing.decode("utf-8")
    compiled, _ = compile_loaded_draft(row, article, markdown)
    new = compiled["articles"][0]
    new_units = {(u["node"], u["part"]): u for u in new["units"]}
    if expected_units != new_units:
        raise ValueError("Legacy and regenerated units differ beyond documented metadata normalization")
    if migration_flags is not None:
        migration_flags.extend(changes)
    return markdown.encode("utf-8")


class DigestSink:
    def __init__(self):
        self.hash = hashlib.sha256()

    def write(self, text):
        self.hash.update(text.encode("utf-8"))


def canonical_digest(path):
    sink = DigestSink()
    ET.canonicalize(from_file=path, out=sink, rewrite_prefixes=True)
    return sink.hash.hexdigest()


def prove_root(source, root, scratch):
    """Compare every parsed XML node, including material outside the articles."""
    ET.register_namespace("", TEI[1:-1])
    ET.ElementTree(root).write(scratch, encoding="utf-8", xml_declaration=True)
    a, b = canonical_digest(source), canonical_digest(scratch)
    if a != b:
        raise ValueError("Full XML canonical roundtrip differs")
    return a


def migrate(root, destination, report_path):
    if sha256(root / SOURCE) != SOURCE_SHA256 or sha256(root / ORIGINAL) != ORIGINAL_SHA:
        raise ValueError("Pinned source bytes changed")
    original_root, original_body = read_body(root / ORIGINAL)
    clean_root, clean_body = read_body(root / SOURCE)
    index = entries(clean_body)
    if len(index) != SOURCE_COUNT or entries(original_body) != index:
        raise ValueError("Original and clean canonical article identity/order differs")
    progress = json.loads((root / PROGRESS).read_text(encoding="utf-8"))
    patches = load_patches([root / PILOT, *sorted((root / FR / "batches").glob("*.json"))])
    expected_count = progress["corpus"]["complete_first_drafts_across_main_and_current_branch"]
    if len(patches) != expected_count or not set(patches) <= {i for i, _ in index}:
        raise ValueError("Frozen French patch inventory differs")
    working = {p.stem: p for p in (root / FR / "working").glob("*.md")}
    if not set(working) <= set(patches):
        raise ValueError("Working manuscript absent from frozen patch inventory")
    for folder in ("sources/markdown-original", "editions/en/classic", "editions/fr"):
        if (destination / folder).exists():
            raise ValueError("Use an empty migration destination: " + folder)

    rows, blockers, review_flags = [], [], []
    counters = {"original_articles": 0, "clean_articles": 0,
                "french_exact_working_copies": 0, "french_converted_legacy": 0}
    for pos, (ident, key) in enumerate(index):
        original, clean = original_body[pos], clean_body[pos]
        original_fingerprint = stable_xml_fingerprint(original)
        source_map = {"article_id": ident, "source_key": key, "source_sha256": ORIGINAL_SHA,
                      "source_article_sha256": original_fingerprint,
                      "nodes": original_nodes(original)}
        original_base = destination / "sources/markdown-original"
        map_path = original_base / "maps" / (ident + ".json")
        map_hash = write_bytes(map_path, json_bytes(source_map))
        restored = reassemble_nodes(json.loads(map_path.read_bytes())["nodes"])
        if stable_xml_fingerprint(restored) != original_fingerprint:
            raise ValueError("Original witness source-map roundtrip mismatch: " + ident)
        original_body[pos] = restored
        source_md = original_markdown(original, source_digest=original_fingerprint).encode("utf-8")
        original_md_hash = write_bytes(original_base / (ident + ".md"), source_md)
        counters["original_articles"] += 1

        row = record(clean)
        source_md = english_markdown(clean, row).encode("utf-8")
        clean_path = destination / "editions/en/classic" / (ident + ".md")
        clean_md_hash = write_bytes(clean_path, source_md)
        clean_body[pos] = reconstruct_english(clean, row, clean_path.read_bytes().decode("utf-8"))
        counters["clean_articles"] += 1

        entry = {"article_id": ident, "source_key": key,
                 "source_position": pos, "original_markdown_sha256": original_md_hash,
                 "original_map_sha256": map_hash,
                 "clean_markdown_sha256": clean_md_hash,
                 "clean_article_sha256": row["source_article_sha256"],
                 "source_words": sum(len(p[2].split()) for p in slots(row)),
                 "mutable_units": len(slots(row)),
                 "source_blocks": len(row["blocks"]),
                 "french_status": "undrafted"}
        if ident in patches:
            legacy = patches[ident]
            existing = working[ident].read_bytes() if ident in working else None
            try:
                article_flags = []
                french = migrated_french(clean, row, legacy, existing, migration_flags=article_flags)
                if existing is not None and french != existing:
                    raise ValueError("Existing working Markdown bytes changed")
                french_hash = write_bytes(destination / "editions/fr" / (ident + ".md"), french)
                counters["french_exact_working_copies" if existing is not None
                         else "french_converted_legacy"] += 1
                entry.update(french_status="migrated_structural_draft_pending_editorial_review",
                             french_markdown_sha256=french_hash,
                             legacy_editorial_status=legacy.get("editorial_status"),
                             legacy_patch_sha256=hashlib.sha256(json_bytes(legacy)).hexdigest())
                if article_flags:
                    entry["migration_review_flags"] = article_flags
                    review_flags.append({"article_id": ident, "source_key": key, "slots": article_flags})
            except ValueError as exc:
                blockers.append({"article_id": ident, "source_key": key, "reason": str(exc)})
                entry["french_status"] = "migration_blocked_legacy_retained"
        rows.append(entry)

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        original_canonical = prove_root(root / ORIGINAL, original_root, tmp / "original.xml")
        clean_canonical = prove_root(root / SOURCE, clean_root, tmp / "clean.xml")
    migrated = counters["french_exact_working_copies"] + counters["french_converted_legacy"]
    report = {
        "schema_version": 1, "baseline_commit": BASELINE,
        "original_source_sha256": ORIGINAL_SHA, "clean_source_sha256": SOURCE_SHA256,
        "original_full_xml_canonical_sha256": original_canonical,
        "clean_full_xml_canonical_sha256": clean_canonical,
        **counters, "french_expected": expected_count, "french_migrated": migrated,
        "french_blockers": blockers,
        "legacy_unchanged_review_flags": review_flags,
        "legacy_unchanged_articles": len(review_flags),
        "legacy_unchanged_slots": sum(len(r["slots"]) for r in review_flags),
        "publication_permitted": False, "editorial_approval_inferred": False,
        "original_markdown_scope": "Reading extraction; exact original text/tails/structure retained in paired source maps.",
        "clean_markdown_scope": "Exact editable source slots; pinned original TEI supplies immutable structure and non-article material.",
        "legacy_patches_and_review_records_retained": True,
        "articles": rows,
    }
    write_bytes(report_path, json_bytes(report))
    print(json.dumps({k: v for k, v in report.items() if k != "articles"}, ensure_ascii=False, indent=2))
    if blockers or migrated != expected_count:
        raise ValueError("French migration incomplete; do not commit generated manuscripts")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    migrate(args.root.resolve(), args.destination.resolve(), args.report.resolve())


if __name__ == "__main__":
    main()
