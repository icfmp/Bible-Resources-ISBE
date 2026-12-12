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

from scripts.migrate_isbe_manuscripts import record, reconstruct_english
from scripts.markdown_translation_bridge import compile_loaded_draft
from scripts.select_translation_pilot import SOURCE_COUNT, SOURCE_SHA256
from scripts.validate_translation_identity import TEI, sha256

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


def active_context(root, proposed_french_ids=()):
    # The revision replay uses article_stats to check stored progress.
    from scripts.integrate_isbe_candidate import verify_complete_repository

    context = verify_complete_repository(root, proposed_french_ids=proposed_french_ids)
    if context["stale_article_corrections"]:
        raise ValueError("Reassess superseded correction evidence before using the revised source")
    return context


def active_progress(context):
    return [context["states"][ident]["progress"] if ident in context["states"] else progress
            for ident, progress in context["inventory"].items()]


def source_revision(progress):
    identity = [(row["article_id"], row["source_markdown_sha256"]) for row in progress]
    return hashlib.sha256(json.dumps(identity, separators=(",", ":")).encode()).hexdigest()


def packets(root, destination, editorial, word_limit=60000):
    if word_limit < 1:
        raise ValueError("Positive word budget required")
    if editorial.resolve() == (root / PROGRESS.parent).resolve():
        raise ValueError("Use a separate output directory for the active progress snapshot")
    context = active_context(root)
    progress = active_progress(context)
    revision = source_revision(progress)
    if destination.exists() and any(destination.iterdir()):
        raise ValueError("Use an empty cache destination")
    destination.mkdir(parents=True, exist_ok=True)
    locators, groups = {}, []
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

    for current in progress:
        ident = current["article_id"]
        state = context["states"].get(ident)
        article = state["article"] if state else context["articles"][ident]
        row = record(article)
        source_md = (root / CLEAN / (ident + ".md")).read_bytes()
        source_hash = hashlib.sha256(source_md).hexdigest()
        if source_hash != current["source_markdown_sha256"]:
            raise ValueError("Source manuscript changed during packet generation: " + ident)
        reconstruct_english(article, row, source_md.decode("utf-8"))
        stats = article_stats(article, row)
        count = stats["source_words"]
        if group and budget + count > word_limit:
            flush()
        packet = {**row, **stats, "source_position": current["source_position"],
                  "markdown_sha256": source_hash, "markdown": source_md.decode("utf-8")}
        group.append(packet)
        budget += count
        total_words += count
    flush()
    if len(locators) != SOURCE_COUNT:
        raise ValueError("Incomplete source cache")
    save(destination / "index.json", {
        "source_sha256": SOURCE_SHA256, "source_revision_sha256": revision,
        "source_articles": len(locators),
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

    # Export an active view without overwriting the immutable migration inventory.
    anomalies = load(root / ANOMALIES)
    save(editorial / "anomalies.json", anomalies)
    save(editorial / "progress.json", {
        **load(root / PROGRESS),
        "source_revision_sha256": revision,
        "articles": progress,
    })
    print(json.dumps({"articles": len(seen), "source_words": total_words,
                      "source_revision_sha256": revision, "packet_files": len(groups),
                      "migrated_drafts": context["summary"]["french_drafts"],
                      "legacy_flag_records": len(anomalies["legacy_flags"]),
                      "legacy_evidence_files": len(anomalies["legacy_evidence_files"]),
                      "migration_flag_articles": len(anomalies["migration_flags"])}))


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


def validate_cohort(root, evidence_path, report, *, drafts=None):
    evidence = load(evidence_path)
    if evidence.get("source_sha256") != SOURCE_SHA256 or evidence.get("language") != "fr":
        raise ValueError("Wrong source or target language")
    rows = evidence["articles"]
    ids = {row["article_id"] for row in rows}
    if not rows or len(ids) != len(rows):
        raise ValueError("Empty cohort or duplicate cohort identity")
    target = (root / TARGET).resolve()
    drafts = drafts.resolve() if drafts is not None else target
    context = active_context(root, ids if drafts == target else ())
    if not ids <= context["articles"].keys():
        raise ValueError("Unknown cohort article identity")
    revision = source_revision(active_progress(context))
    if evidence.get("source_revision_sha256") != revision:
        raise ValueError("Missing or stale active source revision")
    results = []
    for row in rows:
        ident = row["article_id"]
        state = context["states"].get(ident)
        article = state["article"] if state else context["articles"][ident]
        results.append(validate_article(
            article, record(article), (root / CLEAN / (ident + ".md")).read_bytes(),
            (drafts / (ident + ".md")).read_bytes(), row))
    totals = {key: sum(r[key] for r in results) for key in
              ("source_words", "source_blocks", "references", "notes", "mutable_units")}
    save(report, {"source_sha256": SOURCE_SHA256, "source_revision_sha256": revision, "language": "fr",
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
    validate.add_argument("--drafts", type=Path, help="Separate directory of candidate French Markdown")
    args = parser.parse_args()
    if args.action == "prepare":
        packets(args.root.resolve(), args.cache.resolve(), args.editorial.resolve(), args.word_limit)
    else:
        validate_cohort(args.root.resolve(), args.evidence.resolve(), args.report.resolve(),
                        drafts=args.drafts)


if __name__ == "__main__":
    main()
