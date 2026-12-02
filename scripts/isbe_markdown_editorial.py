#!/usr/bin/env python3
"""Source-pinned article packet cache and local two-pass editorial checks.

The pinned clean TEI supplies immutable structure. Markdown supplies editable
text. A local structural receipt is not a semantic or independent approval.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from collections import Counter

from scripts.inventory_markdown_migration import FR, SOURCE, PILOT
from scripts.migrate_isbe_manuscripts import record, reconstruct_english
from scripts.markdown_translation_bridge import compile_loaded_draft
from scripts.select_translation_pilot import SOURCE_COUNT, SOURCE_SHA256
from scripts.validate_translation_identity import TEI, entries, read_body, sha256

RECEIPT = Path("migration/MANUSCRIPT_ROUNDTRIP.json")
CLEAN = Path("editions/en/classic")
TARGET = Path("editions/fr")
PROGRESS = Path("editorial/progress.json")
ANOMALIES = Path("editorial/anomalies.json")


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def article_stats(article, row):
    return {
        "source_words": sum(len(p[2].split()) for _, _, parts in row["blocks"]
                            for p in parts if isinstance(p, list)),
        "source_blocks": len(row["blocks"]),
        "references": sum(1 for _ in article.iter(TEI + "ref")),
        "notes": sum(1 for _ in article.iter(TEI + "note")),
    }


def packets(root, destination, editorial, word_limit=60000):
    if word_limit < 1:
        raise ValueError("Positive word budget required")
    if sha256(root / SOURCE) != SOURCE_SHA256:
        raise ValueError("Pinned clean source changed")
    receipt = load(root / RECEIPT)
    if (receipt["clean_source_sha256"] != SOURCE_SHA256
            or receipt["french_blockers"] or receipt["french_migrated"] != receipt["french_expected"]):
        raise ValueError("Unverified manuscript migration")
    _, body = read_body(root / SOURCE)
    index = entries(body)
    if len(index) != SOURCE_COUNT or len(receipt["articles"]) != len(index):
        raise ValueError("Corpus inventory differs")
    if destination.exists() and any(destination.iterdir()):
        raise ValueError("Use an empty cache destination")
    destination.mkdir(parents=True, exist_ok=True)
    locators, ledger, groups = {}, [], []
    group, budget, total_words = [], 0, 0

    def flush():
        nonlocal group, budget
        if not group:
            return
        name = f"packet-{len(groups)+1:04d}.jsonl"
        path = destination / name
        with path.open("x", encoding="utf-8", newline="\n") as out:
            for n, packet in enumerate(group, 1):
                key = packet["article_id"]
                if key in locators:
                    raise ValueError("Duplicate cached source article")
                locators[key] = {"file": name, "line": n}
                out.write(json.dumps(packet, ensure_ascii=False, separators=(",", ":")) + "\n")
        groups.append({"file": name, "articles": len(group), "source_words": budget,
                       "sha256": sha256(path)})
        group, budget = [], 0

    for pos, ((ident, key), old) in enumerate(zip(index, receipt["articles"], strict=True)):
        if (ident, key, pos) != (old["article_id"], old["source_key"], old["source_position"]):
            raise ValueError("Migration receipt/source identity mismatch")
        article = body[pos]
        row = record(article)
        path = root / CLEAN / (ident + ".md")
        source_md = path.read_bytes()
        source_hash = hashlib.sha256(source_md).hexdigest()
        if source_hash != old["clean_markdown_sha256"]:
            raise ValueError("Source manuscript drift: " + ident)
        reconstruct_english(article, row, source_md.decode("utf-8"))
        stats = article_stats(article, row)
        count = stats["source_words"]
        if group and budget + count > word_limit:
            flush()
        packet = {**row, **stats, "source_position": pos, "markdown_sha256": source_hash,
                  "markdown": source_md.decode("utf-8")}
        group.append(packet)
        budget += count
        total_words += count
        target_path = root / TARGET / (ident + ".md")
        target_hash = old.get("french_markdown_sha256")
        if bool(target_hash) != target_path.exists():
            raise ValueError("French migration presence mismatch: " + ident)
        if target_hash and sha256(target_path) != target_hash:
            raise ValueError("French migration manuscript changed: " + ident)
        ledger.append({
            "article_id": ident, "source_key": key, "source_position": pos,
            "source_markdown_sha256": source_hash, **stats,
            "target_markdown_sha256": target_hash,
            "first_draft": "migrated" if target_hash else "not_started",
            "structural_check": "migration_verified" if target_hash else "not_started",
            "comparative_review": "legacy_evidence_not_reconciled" if target_hash else "not_started",
            "independent_editorial_review": "pending" if target_hash else "not_started",
            "migration_review_flags": old.get("migration_review_flags", []),
        })
    flush()
    if len(locators) != SOURCE_COUNT:
        raise ValueError("Incomplete source cache")
    save(destination / "index.json", {
        "source_sha256": SOURCE_SHA256, "source_articles": len(locators),
        "word_budget": word_limit, "source_words": total_words,
        "packets": groups, "articles": locators,
        "cache_is_disposable": True, "publication_permitted": False,
    })
    # Reopen the packet files, verify every line and the exact source bytes.
    seen = set()
    for group_info in groups:
        path = destination / group_info["file"]
        if sha256(path) != group_info["sha256"]:
            raise ValueError("Cache checksum mismatch")
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            packet = json.loads(line)
            ident = packet["article_id"]
            if ident in seen or locators[ident] != {"file": path.name, "line": n}:
                raise ValueError("Cache index/line mismatch")
            seen.add(ident)
            if packet["markdown"].encode("utf-8") != (root / CLEAN / (ident + ".md")).read_bytes():
                raise ValueError("Cache changed committed source manuscript")
    if len(seen) != SOURCE_COUNT:
        raise ValueError("Cache readback incomplete")

    # Preserve the full legacy review trail and copy explicit anomaly arrays
    # without deduplication, paraphrase or inferred resolution.
    flag_records, evidence_files = [], []
    review_paths = sorted((root / FR / "cohorts").glob("*.json"))
    review_paths += sorted((root / FR / "reviews").rglob("*"))
    wave_paths = sorted((root / FR / "work-in-progress").glob("WAVE*.json"))
    pilot_flags = root / PILOT.parent / "SOURCE_REVIEW_FLAGS.json"
    for path in [*wave_paths, pilot_flags]:
        data = load(path)
        keys = ("source_flags", "source_witness_and_display_flags", "items")
        for key in keys:
            if key in data:
                if not isinstance(data[key], list):
                    raise ValueError("Unrecognized legacy anomaly schema: " + str(path))
                for n, flag in enumerate(data[key]):
                    flag_records.append({"legacy_path": str(path.relative_to(root)),
                                         "legacy_field": key, "legacy_index": n, "record": flag})
    for path in [*review_paths, *wave_paths, pilot_flags, root / RECEIPT]:
        if path.is_file():
            evidence_files.append({"path": str(path.relative_to(root)), "sha256": sha256(path)})
    save(editorial / "anomalies.json", {
        "source_sha256": SOURCE_SHA256,
        "legacy_flags": flag_records,
        "migration_flags": receipt["legacy_unchanged_review_flags"],
        "legacy_evidence_files": evidence_files,
        "resolution_inferred": False,
    })
    save(editorial / "progress.json", {
        "source_sha256": SOURCE_SHA256, "language": "fr",
        "publication_permitted": False,
        "legacy_evidence_preserved": True,
        "legacy_independent_approvals_inferred": 0,
        "articles": ledger,
    })
    print(json.dumps({"articles": len(seen), "source_words": total_words,
                      "packet_files": len(groups),
                      "migrated_drafts": sum(bool(r["target_markdown_sha256"]) for r in ledger),
                      "legacy_flag_records": len(flag_records),
                      "legacy_evidence_files": len(evidence_files),
                      "migration_flag_articles": len(receipt["legacy_unchanged_review_flags"])}))


def validate_article(article, row, clean_md, target_md, evidence):
    """Prove structure; require a separate explicit comparison attestation."""
    ident = row["article_id"]
    reconstruct_english(article, row, clean_md.decode("utf-8"))
    source_hash = hashlib.sha256(clean_md).hexdigest()
    target_hash = hashlib.sha256(target_md).hexdigest()
    if (evidence.get("article_id") != ident
            or evidence.get("source_markdown_sha256") != source_hash
            or evidence.get("target_markdown_sha256") != target_hash
            or evidence.get("translation_pass_completed") is not True
            or evidence.get("comparison_pass_completed") is not True
            or not isinstance(evidence.get("comparison_notes"), str)
            or not evidence["comparison_notes"].strip()):
        raise ValueError("Missing or stale two-pass evidence: " + ident)
    patch, result = compile_loaded_draft(row, article, target_md.decode("utf-8"))
    if len(patch["articles"]) != 1 or result["human_editorial_approvals"] != 0:
        raise ValueError("Invalid local structural receipt")
    return {"article_id": ident, "source_key": row["source_key"],
            "source_markdown_sha256": source_hash, "target_markdown_sha256": target_hash,
            **article_stats(article, row),
            "mutable_units": result["source_mutable_text_units"],
            "structural_check": "passed",
            "comparative_review": "translator_attested",
            "comparison_notes": evidence["comparison_notes"],
            "independent_editorial_review": "not_performed",
            "publication_permitted": False}


def validate_cohort(root, evidence_path, report):
    if sha256(root / SOURCE) != SOURCE_SHA256:
        raise ValueError("Pinned source changed")
    evidence = load(evidence_path)
    if evidence.get("source_sha256") != SOURCE_SHA256 or evidence.get("language") != "fr":
        raise ValueError("Wrong source or target language")
    _, body = read_body(root / SOURCE)
    by_id = {ident: body[pos] for pos, (ident, _) in enumerate(entries(body))}
    seen, results = set(), []
    for row in evidence["articles"]:
        ident = row["article_id"]
        if ident in seen or ident not in by_id:
            raise ValueError("Duplicate or unknown cohort identity")
        seen.add(ident)
        article = by_id[ident]
        results.append(validate_article(
            article, record(article), (root / CLEAN / (ident + ".md")).read_bytes(),
            (root / TARGET / (ident + ".md")).read_bytes(), row))
    if not results:
        raise ValueError("Empty cohort")
    totals = {key: sum(r[key] for r in results) for key in
              ("source_words", "source_blocks", "references", "notes", "mutable_units")}
    save(report, {"source_sha256": SOURCE_SHA256, "language": "fr",
                  "articles": results, "article_count": len(results), **totals,
                  "evidence_sha256": sha256(evidence_path),
                  "semantic_quality_certified_by_automation": False,
                  "independent_editorial_approvals": 0, "publication_permitted": False})
    print(json.dumps({"articles": len(results), **totals}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    prepare = sub.add_parser("prepare")
    prepare.add_argument("--root", type=Path, default=Path("."))
    prepare.add_argument("--cache", type=Path, required=True)
    prepare.add_argument("--editorial", type=Path, required=True)
    prepare.add_argument("--word-limit", type=int, default=60000)
    validate = sub.add_parser("validate-cohort")
    validate.add_argument("--root", type=Path, default=Path("."))
    validate.add_argument("--evidence", type=Path, required=True)
    validate.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "prepare":
        packets(args.root.resolve(), args.cache.resolve(), args.editorial.resolve(), args.word_limit)
    else:
        validate_cohort(args.root.resolve(), args.evidence.resolve(), args.report.resolve())


if __name__ == "__main__":
    main()
