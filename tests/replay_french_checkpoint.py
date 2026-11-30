#!/usr/bin/env python3
"""Replay the latest committed checkpoint in an isolated temporary directory."""
import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from scripts.compile_french_cohort import process, plan_cohort
from scripts.isbe_translation_jsonl import read_jsonl


def replay(root, archive, source):
    progress_path = sorted((root / "work-in-progress").glob("WAVE*_PROGRESS.json"))[-1]
    progress = json.loads(progress_path.read_text(encoding="utf-8"))
    parent = progress["previous_translation_commit"]
    last_batch = progress["batch_files"][-1]
    previous = json.loads(subprocess.check_output(
        ["git", "show", f"{parent}:{progress_path.as_posix()}"], text=True))
    batch = json.loads((root / "batches" / last_batch).read_text(encoding="utf-8"))
    queue = Path(previous["source_queue"]["round_paths"][-1])
    records = read_jsonl(queue / "SOURCE.jsonl")
    offset = previous["source_queue"]["current_round_processed_templates"]
    selected = records[offset:offset+len(batch["articles"])]
    request = {
        "schema_version": 1, "source_sha256": progress["source_sha256"],
        "progress": progress_path.name, "round": previous["source_queue"]["current_round"],
        "start_line": offset + 1, "articles": [],
    }
    for record, article in zip(selected, batch["articles"], strict=True):
        assert record["article_id"] == article["article_id"]
        units = {(u["node"], u["part"]): u for u in article["units"]}
        blocks = {}
        for number, _, parts in record["blocks"]:
            values = []
            for part in parts:
                if isinstance(part, list):
                    unit = units[(part[0], part[1])]
                    assert part[2] == unit["source"]
                    values.append({"keep": unit["reason"]} if unit["action"] == "preserve" else unit["target"])
            if values:
                blocks[str(number)] = values[0] if len(values) == 1 else values
        request["articles"].append({"article_id": record["article_id"], "blocks": blocks})
    with tempfile.TemporaryDirectory() as folder:
        scratch = Path(folder)
        for directory in ("batches", "working", "work-in-progress"):
            (scratch / directory).mkdir()
        (scratch / "source-queue").symlink_to((root / "source-queue").resolve(), target_is_directory=True)
        for file in (root / "batches").glob("*.json"):
            if file.name != last_batch:
                (scratch / "batches" / file.name).symlink_to(file.resolve())
        (scratch / "work-in-progress" / progress_path.name).write_text(
            json.dumps(previous), encoding="utf-8")
        request_path = scratch / "request.json"
        request_path.write_text(json.dumps(request), encoding="utf-8")
        process(scratch, archive, source, request_path, parent)
        regenerated = json.loads((scratch / "work-in-progress" / progress_path.name).read_text(encoding="utf-8"))
        generated_name = regenerated["batch_files"][-1]
        generated = json.loads((scratch / "batches" / generated_name).read_text(encoding="utf-8"))
        assert generated == batch, "Replayed canonical patch differs from committed patch"
        # Replay compares content, not historical naming conventions.
        for key in ("corpus", "status"):
            assert regenerated[key] == progress[key], key
        for key in progress:
            if key.startswith("source_") and key.removeprefix("source_").replace("_", "").isdigit():
                assert regenerated[key] == progress[key], key
        for article in batch["articles"]:
            ident = article["article_id"]
            # The header key ordering may differ; compare parsed Markdown and exact block text.
            from scripts.translation_markdown_layout import read_draft
            original = (root / "working" / (ident+".md")).read_text(encoding="utf-8")
            rebuilt = (scratch / "working" / (ident+".md")).read_text(encoding="utf-8")
            assert read_draft(original) == read_draft(rebuilt), ident
    current = progress.get("current_partial_cohort")
    if current:
        start = current["source_line_ranges"][0]["range"][0] - 1
        assert plan_cohort(records, start, progress["cohort_policy"]["source_word_limit"]) == (
            current["planned_end_line"], current["planned_source_words"], current["next_excluded_article_words"])
    print("REAL_CANONICAL_CHECKPOINT_REPLAY_OK", last_batch, len(batch["articles"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("root", "archive", "source"):
        parser.add_argument("--"+name, required=True, type=Path)
    args = parser.parse_args()
    replay(args.root, args.archive, args.source)
