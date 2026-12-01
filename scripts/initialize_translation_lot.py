"""Initialize a new contiguous translation lot using the pinned TEI and existing queue.
No editorial acceptance or publication is granted, and a replay never resets progress.
"""
from pathlib import Path
import json

from scripts.apply_translation_batches import load_patches
from scripts.compile_french_cohort import plan_cohort
from scripts.select_translation_pilot import SOURCE_COUNT, SOURCE_SHA256
from scripts.validate_translation_identity import entries, read_body, sha256
from scripts.validate_translation_worklists import load_worklist, validate


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def initialize_roster(root, source, config):
    lot = config["new_lot"]
    first, last = lot["start"], lot["end"]
    if not (1 <= first <= last <= SOURCE_COUNT and last-first+1 <= 1000):
        raise ValueError("Invalid new canonical lot range")
    if sha256(source) != SOURCE_SHA256:
        raise ValueError("Pinned source changed")
    canonical = entries(read_body(source)[1])
    if len(canonical) != SOURCE_COUNT:
        raise ValueError("Canonical source count changed")
    path = Path(config["roster"])
    expected = root / "worklists" / f"wave-{lot['wave']:02d}" / f"{first:04d}-{last:04d}.json"
    if path != expected:
        raise ValueError("Roster path does not match canonical range")
    previous = sorted((load_worklist(p) for p in (root/"worklists").glob("*/*.json") if p != path), key=lambda x: x["start"])
    cursor = 1
    for roster in previous:
        if roster["start"] != cursor:
            raise ValueError("Noncontiguous existing assignments")
        cursor = roster["end"] + 1
    if cursor != first:
        raise ValueError("New lot overlaps or skips canonical assignments")
    data = dict(schema_version=1, kind="source_locked_translation_worklist",
                source_work="ISBE 1915, corrected historical English edition",
                source_sha256=SOURCE_SHA256, source_article_count=SOURCE_COUNT,
                translation_language=config["translation_language"], wave=lot["wave"],
                lot=lot["lot"], start=first, end=last, article_count=last-first+1,
                status="queued_requires_verified_full_article", publication_permitted=False,
                entries=[dict(index=i, source_key=key, article_id=ident)
                         for i, (ident, key) in enumerate(canonical[first-1:last], first)])
    if path.exists():
        if load_worklist(path) != data:
            raise ValueError("Refusing to overwrite an existing frozen roster")
    else:
        write_json(path, data)
    validate(source, [path], expected_start=first, expected_entries=last-first+1)


def initialize_progress(root, source, config, manifest, records, patch_files, parent):
    lot = config["new_lot"]
    first, last = lot["start"], lot["end"]
    number = lot["lot"]
    progress_path = root/"work-in-progress"/f"WAVE{number:02d}_PROGRESS.json"
    if progress_path.exists():
        existing = json.loads(progress_path.read_text(encoding="utf-8"))
        if existing["source_sha256"] != SOURCE_SHA256 or existing["source_queue"]["round_paths"] != [config["output"]]:
            raise ValueError("Existing progress does not match queue")
        return
    previous = json.loads((root/"work-in-progress"/f"WAVE{number-1:02d}_PROGRESS.json").read_text(encoding="utf-8"))
    if previous["source_sha256"] != SOURCE_SHA256 or previous["publication_permitted"] is not False:
        raise ValueError("Untrusted previous progress")
    prior = [v for k, v in previous.items() if k.startswith("source_") and isinstance(v, dict) and "remaining_undrafted" in v]
    if len(prior) != 1 or prior[0]["remaining_undrafted"] != 0:
        raise ValueError("Previous lot not complete")
    patches = load_patches(patch_files)
    canonical = dict(entries(read_body(source)[1]))
    if any(canonical.get(ident) != patch["source_key"] for ident, patch in patches.items()):
        raise ValueError("Existing draft identity differs from canonical source")
    if len(patches) != previous["corpus"]["complete_first_drafts_across_main_and_current_branch"]:
        raise ValueError("Existing patch inventory disagrees with prior progress")
    roster = load_worklist(Path(config["roster"]))
    original = [row["article_id"] for row in roster["entries"]]
    pending = [ident for ident in original if ident not in patches]
    if [row["article_id"] for row in manifest["articles"]] != pending or [row["article_id"] for row in records] != pending:
        raise ValueError("Queue does not contain every pending article in canonical order")
    drafted = len(original)-len(pending)
    if not pending:
        raise ValueError("No pending source articles")
    end, words, next_words = plan_cohort(records, 0, previous["cohort_policy"]["source_word_limit"])
    round_name = Path(config["output"]).name
    data = {
        "schema_version": 1, "kind": f"french_isbe_wave{number:02d}_draft_checkpoint",
        "translation_language": config["translation_language"], "source_sha256": SOURCE_SHA256,
        "branch": previous["branch"], f"wave{number:02d}_issue": lot["issue"],
        "previous_wave_issue": lot["previous_issue"], "status": "source_queue_ready_no_new_drafts",
        "publication_permitted": False, "editorially_accepted": 0, "translation_pr_permitted": False,
        f"source_{first:04d}_{last:04d}": {"total": len(original), "previous_pilot_drafts": drafted,
             "new_complete_drafts_on_branch": 0, "complete_first_drafts": drafted,
             "remaining_undrafted": len(pending)},
        "corpus": {"total_original_entries": SOURCE_COUNT, "complete_first_drafts_across_main_and_current_branch": len(patches)},
        "source_queue": {"rounds_completed": [], "original_article_templates": len(pending),
             "verified_unique_article_ids": len(set(pending)), "round_paths": [config["output"]],
             "current_round": round_name, "requested_templates": config["limit"],
             "checks": "Pinned canonical roster, complete pending queue, unique IDs and existing draft inventory verified.",
             "current_round_processed_templates": 0},
        "previous_translation_commit": parent, "cohort_policy": previous["cohort_policy"],
        "batch_files": [], "source_witness_and_display_flags": [],
        "next_action": f"Resume {round_name} line 1 ({records[0]['source_key']}).",
        "first_cohort_plan": {"articles": end, "source_words_whitespace_count": words,
             "start_line": 1, "end_line": end, "next_excluded_article_words": next_words},
    }
    write_json(progress_path, data)
