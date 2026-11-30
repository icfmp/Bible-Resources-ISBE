#!/usr/bin/env python3
"""Compile a contiguous French draft checkpoint using the existing canonical bridge.

Only the translated prose and explicit unchanged-slot reasons are supplied by
the editor. All source text, immutable anchors, patches and counters are derived.
A failed compilation writes no repository outputs. Never grants editorial approval.
"""
from __future__ import annotations

import argparse
import json
import re
import tempfile
from pathlib import Path

from scripts.apply_translation_batches import apply, load_patches
from scripts.isbe_translation_jsonl import compile_group, read_jsonl, slots
from scripts.select_translation_pilot import SOURCE_SHA256


def compact_target(record, entry):
    """Expand numbered blocks, restoring exact source boundary whitespace."""
    if set(entry) - {"article_id", "blocks", "flags"}:
        raise ValueError("Unexpected editor input fields")
    if entry["article_id"] != record["article_id"]:
        raise ValueError("Wrong original article identity")
    blocks = entry["blocks"]
    if not isinstance(blocks, dict):
        raise ValueError("Expected numbered original block mapping")
    targets, preserve, used = [], {}, set()
    for block_id, _, parts in record["blocks"]:
        source_slots = [p for p in parts if isinstance(p, list)]
        if not source_slots:
            continue
        key = str(block_id)
        if key not in blocks:
            raise ValueError(f"Missing original block {key}")
        used.add(key)
        supplied = blocks[key]
        values = supplied if isinstance(supplied, list) else [supplied]
        if len(values) != len(source_slots):
            raise ValueError(f"Wrong translation slot count in block {key}")
        for (ordinal, part, original), value in zip(source_slots, values):
            if isinstance(value, dict):
                if set(value) != {"keep"} or not isinstance(value["keep"], str) or not value["keep"].strip():
                    raise ValueError("Unchanged slots need an explicit editorial reason")
                preserve[f"{ordinal}:{part}"] = value["keep"]
                targets.append(original)
                continue
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"Missing translation in block {key}")
            leading = re.match(r"\s*", original).group()
            trailing = re.search(r"\s*$", original).group()
            translated = value
            if leading and not re.match(r"\s", translated):
                translated = leading + translated
            if trailing and not re.search(r"\s$", translated):
                translated += trailing
            if translated == original:
                raise ValueError(f"Unchanged text needs an explicit keep reason: {ordinal}:{part}")
            targets.append(translated)
    if set(blocks) != used:
        raise ValueError("Unexpected or noneditable original block")
    flags = entry.get("flags", [])
    if not isinstance(flags, list) or any(not isinstance(f, str) or not f.strip() for f in flags):
        raise ValueError("Source-witness flags must be nonempty strings")
    return {"article_id": record["article_id"], "targets": targets, "preserve": preserve}


def word_count(record):
    return sum(len(original.split()) for _, _, original in slots(record))


def plan_cohort(records, offset, limit):
    """Select whole consecutive articles; permit a single oversized entry."""
    if not 0 <= offset < len(records) or limit < 1:
        raise ValueError("Invalid source queue cursor or word limit")
    total, end = 0, offset
    for record in records[offset:]:
        words = word_count(record)
        if end > offset and total + words > limit:
            break
        total += words
        end += 1
        if total >= limit:
            break
    return end, total, word_count(records[end]) if end < len(records) else None


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def process(root, archive, source, request_path, parent):
    request = json.loads(request_path.read_text(encoding="utf-8"))
    if set(request) != {"schema_version", "source_sha256", "progress", "round", "start_line", "articles"}:
        raise ValueError("Unexpected checkpoint request schema")
    if request["schema_version"] != 1 or request["source_sha256"] != SOURCE_SHA256:
        raise ValueError("Wrong source revision")
    name = request["progress"]
    if not isinstance(name, str) or not re.fullmatch(r"WAVE[0-9]+_PROGRESS\.json", name):
        raise ValueError("Unsafe progress filename")
    progress_path = root / "work-in-progress" / name
    p = json.loads(progress_path.read_text(encoding="utf-8"))
    if p["source_sha256"] != SOURCE_SHA256 or p["publication_permitted"] is not False or p["translation_pr_permitted"] is not False:
        raise ValueError("Untrusted progress state")
    q = p["source_queue"]
    round_name = q["current_round"]
    if request["round"] != round_name:
        raise ValueError("Request does not match the current source round")
    queue = Path(q["round_paths"][-1])
    if not queue.resolve().is_relative_to((root / "source-queue").resolve()) or queue.name != round_name:
        raise ValueError("Unsafe source queue path")
    records = read_jsonl(queue / "SOURCE.jsonl")
    offset = q["current_round_processed_templates"]
    if request["start_line"] != offset + 1:
        raise ValueError("Stale checkpoint or nonconsecutive queue position")
    articles = request["articles"]
    if not isinstance(articles, list) or not articles:
        raise ValueError("Empty checkpoint")
    end = offset + len(articles)
    if end > len(records):
        raise ValueError("Checkpoint exceeds current queue")
    limit = p["cohort_policy"]["source_word_limit"]
    c = p.get("current_partial_cohort")
    if c is None:
        planned_end, planned_words, next_words = plan_cohort(records, offset, limit)
        c = dict(kind="partial_word_limit_cohort", source_line_ranges=[{"round": round_name, "range": [offset+1, offset]}],
                 new_articles=0, source_words_whitespace_count=0, word_limit=limit,
                 source_mutable_units=0, translated_units=0, preserved_units=0, source_blocks=0,
                 protected_keep_markers=0, protected_structure_markers_total=0, editorial_approvals=0,
                 planned_articles=planned_end-offset, planned_source_words=planned_words,
                 planned_end_line=planned_end, next_excluded_article_words=next_words)
    else:
        start = c["source_line_ranges"][0]["range"][0] - 1
        if c["source_line_ranges"] != [{"round": round_name, "range": [start+1, offset]}]:
            raise ValueError("Current cohort is not contiguous")
        planned_end, planned_words, next_words = plan_cohort(records, start, limit)
        if (c["planned_end_line"], c["planned_source_words"], c["next_excluded_article_words"]) != (planned_end, planned_words, next_words):
            raise ValueError("Existing cohort plan differs from canonical source queue")
        if c["source_words_whitespace_count"] != sum(word_count(x) for x in records[start:offset]) or c["new_articles"] != offset-start:
            raise ValueError("Existing cohort counters do not match source queue")
    if end > planned_end:
        raise ValueError("Checkpoint crosses the planned cohort boundary")
    selected = records[offset:end]
    targets = [compact_target(rec, entry) for rec, entry in zip(selected, articles)]
    old_batches = sorted((root / "batches").glob("*.json"))
    old = load_patches([Path("workspace/pilots/isbe-1915-fr/draft-patches.json"), *old_batches])
    ids = {x["article_id"] for x in selected}
    if ids & set(old) or any((root / "working" / (ident + ".md")).exists() for ident in ids):
        raise ValueError("Refusing to overwrite an existing translation")
    if len(ids) != len(selected):
        raise ValueError("Duplicated queue identity")
    batch, manuscripts, reports = compile_group(archive, selected, targets)
    # Validate canonical source and complete TEI reconstruction before any outputs.
    with tempfile.TemporaryDirectory() as temp:
        temp = Path(temp)
        candidate = temp / "batch.json"
        write_json(candidate, batch)
        report = apply(source, [candidate], output=temp/"excerpt.xml", report_path=temp/"report.json")
        if (report["complete_unreviewed_drafts"] != len(selected)
                or report["partial_unreviewed_drafts"] != 0
                or not report["all_english_canonical_keys_and_ids_unchanged"]
                or report["publication_permitted"]):
            raise ValueError("Canonical TEI checkpoint failed")
    n = len(selected)
    prefix = max(int(x.name.split("-", 1)[0]) for x in old_batches) + 1
    wave = name.removesuffix("_PROGRESS.json").lower()
    span = f"{end:03d}" if n == 1 else f"{offset+1:03d}-{end:03d}"
    batch_name = f"{prefix:04d}-{wave}-{round_name.replace('-', '')}-{span}.json"
    batch_path = root / "batches" / batch_name
    if batch_path.exists():
        raise ValueError("Batch output already exists")
    lot_keys = [k for k in p if re.fullmatch(r"source_[0-9]+_[0-9]+", k)]
    if len(lot_keys) != 1:
        raise ValueError("Progress does not contain a unique lot")
    lot = p[lot_keys[0]]
    if lot["remaining_undrafted"] < n:
        raise ValueError("Checkpoint exceeds lot")
    lot["new_complete_drafts_on_branch"] += n
    lot["complete_first_drafts"] += n
    lot["remaining_undrafted"] -= n
    p["corpus"]["complete_first_drafts_across_main_and_current_branch"] += n
    p["status"] = f'{lot["new_complete_drafts_on_branch"]}_new_complete_source_locked_first_drafts_pending_independent_editorial_review'
    p["previous_translation_commit"] = parent
    p.pop("last_translation_tree", None)  # Do not record a stale or self-referential tree hash.
    p["batch_files"].append(batch_name)
    for rec, entry in zip(selected, articles):
        for flag in entry.get("flags", []):
            p["source_witness_and_display_flags"].append(dict(key=rec["source_key"], kind="source_witness_review", detail=flag))
    q["current_round_processed_templates"] = end
    q["checks"] += f" Lines {offset+1}–{end}: canonical Markdown compilation and TEI reconstruction passed before commit."
    c["source_line_ranges"][0]["range"][1] = end
    c["new_articles"] += n
    c["source_words_whitespace_count"] += sum(map(word_count, selected))
    for report in reports:
        c["source_mutable_units"] += report["source_mutable_text_units"]
        c["translated_units"] += report["translated_units"]
        c["preserved_units"] += report["explicit_preserved_units"]
        c["source_blocks"] += report["source_paragraphs"]
    marks = [part for rec in selected for _, _, parts in rec["blocks"] for part in parts if isinstance(part, str)]
    c["protected_structure_markers_total"] += len(marks)
    c["protected_keep_markers"] += sum(mark.startswith("⟦ISBE:KEEP:") for mark in marks)
    c["validation"] = "Canonical Markdown compilation and complete TEI reconstruction passed before commit; independent editorial review pending."
    if end == planned_end:
        if c["source_words_whitespace_count"] != planned_words or c["new_articles"] != c["planned_articles"]:
            raise ValueError("Completed cohort counters do not match the plan")
        c["kind"] = "completed_word_limit_cohort"
        c["next_article_source_words"] = next_words
        c["articles_previously_committed_in_partial_checkpoints"] = c["new_articles"] - n
        c["articles_added_in_closing_commit"] = n
        p["last_cohort_completion"] = c
        p.pop("current_partial_cohort", None)
    else:
        p["current_partial_cohort"] = c
    p["next_action"] = (f"Resume {round_name} line {end+1} ({records[end]['source_key']})."
                        if end < len(records) else "Current source round exhausted; reconcile lot and stage next queue if required.")
    # All checks passed. Only generated files and the progress registry are written.
    for ident, text in manuscripts.items():
        (root / "working" / (ident+".md")).write_text(text, encoding="utf-8")
    write_json(batch_path, batch)
    write_json(progress_path, p)
    print(json.dumps({"batch": batch_name, "articles": n, "cohort": c, "lot": lot, "corpus": p["corpus"]}, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("root", "archive", "source", "request"):
        parser.add_argument("--"+name, required=True, type=Path)
    parser.add_argument("--parent", required=True)
    args = parser.parse_args()
    process(args.root, args.archive, args.source, args.request, args.parent)


if __name__ == "__main__":
    main()
