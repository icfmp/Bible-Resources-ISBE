#!/usr/bin/env python3
"""Read-only inventory of the pinned ISBE French migration baseline.

Reconstruct the committed source-locked draft inventory using the existing
validator. Do not translate, relocate or approve any article.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import tempfile

from scripts.apply_translation_batches import apply, load_patches
from scripts.select_translation_pilot import SOURCE_COUNT, SOURCE_SHA256
from scripts.translation_markdown_layout import read_draft
from scripts.validate_translation_identity import entries, read_body, sha256

FR = Path("workspace/translations/isbe-1915/fr")
SOURCE = Path("sources/cleaned/encyclopedias/en/isbe-1915/ISBE.xml")
PILOT = Path("workspace/pilots/isbe-1915-fr/draft-patches.json")
PROGRESS = FR / "work-in-progress/WAVE06_PROGRESS.json"
BASELINE = "cd2a833cd4a4d914c116567f1e42ed8f506ac27c"


def inventory(root: Path) -> dict:
    source = root / SOURCE
    progress = json.loads((root / PROGRESS).read_text(encoding="utf-8"))
    if sha256(source) != SOURCE_SHA256 or progress["source_sha256"] != SOURCE_SHA256:
        raise ValueError("Pinned historical source mismatch")
    _, body = read_body(source)
    canonical = dict(entries(body))
    if len(canonical) != SOURCE_COUNT:
        raise ValueError("Canonical article count mismatch")
    batches = sorted((root / FR / "batches").glob("*.json"))
    paths = [root / PILOT, *batches]
    patches = load_patches(paths)
    if len(set(p["source_key"] for p in patches.values())) != len(patches):
        raise ValueError("Duplicate original keys in draft patches")
    if any(canonical.get(k) != p["source_key"] for k, p in patches.items()):
        raise ValueError("Unknown draft identity or changed key")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        validated = apply(source, paths, output=tmp / "fr.xml",
                          report_path=tmp / "report.json")
    manifests = {}
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8"))
        for article in data["articles"]:
            ident = article["article_id"]
            if ident in manifests:
                raise ValueError("Duplicate patch origin: " + ident)
            manifests[ident] = str(path.relative_to(root))
    working = {}
    for path in sorted((root / FR / "working").glob("*.md")):
        md = path.read_text(encoding="utf-8")
        header, blocks = read_draft(md)
        ident = path.stem
        patch = patches.get(ident)
        if (ident != header.get("article_id") or patch is None
                or header.get("source_key") != patch["source_key"]
                or header.get("source_article_sha256") != patch["source_article_sha256"]
                or header.get("source_sha256") != SOURCE_SHA256):
            raise ValueError("Working manuscript identity mismatch: " + ident)
        working[ident] = {"path": str(path.relative_to(root)),
                          "sha256": sha256(path), "blocks": len(blocks)}
    expected = progress["corpus"]["complete_first_drafts_across_main_and_current_branch"]
    counts_match = (validated["complete_unreviewed_drafts"] == expected
                    and validated["partial_unreviewed_drafts"] == 0
                    and len(patches) == expected
                    and validated["publication_permitted"] is False
                    and validated["all_english_canonical_keys_and_ids_unchanged"])
    if not counts_match:
        raise ValueError("Draft reconciliation failed: registered=%d reconstructed=%d partial=%d"
                         % (expected, validated["complete_unreviewed_drafts"],
                            validated["partial_unreviewed_drafts"]))
    rows = []
    for ident, key in canonical.items():
        p = patches.get(ident)
        row = {"article_id": ident, "source_key": key}
        if p is None:
            row["status"] = "undrafted"
        else:
            row.update(status="complete_structural_draft_pending_editorial_review",
                       patch_path=manifests[ident],
                       patch_sha256=hashlib.sha256(json.dumps(
                           p, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":")).encode("utf-8")).hexdigest(),
                       mutable_units=len(p["units"]),
                       working_manuscript=working.get(ident))
        rows.append(row)
    return {
        "schema_version": 1,
        "baseline_commit": BASELINE,
        "source_sha256": SOURCE_SHA256,
        "source_articles": len(canonical),
        "registered_first_drafts": expected,
        "validated_complete_structural_drafts": validated["complete_unreviewed_drafts"],
        "partial_drafts": validated["partial_unreviewed_drafts"],
        "patch_files_including_pilot": len(paths),
        "existing_working_manuscripts": len(working),
        "patch_only_drafts": len(set(patches) - set(working)),
        "undrafted": len(canonical) - len(patches),
        "legacy_progress_sha256": sha256(root / PROGRESS),
        "publication_permitted": False,
        "editorial_approval_inferred": False,
        "limitations": [
            "Existing working manuscript headers and identity verified; full content/patch equality is a separate migration gate.",
            "Structural draft reconstruction does not establish semantic completeness or independent editorial approval.",
            "Source witness, review and restoration flags are retained in the frozen baseline; migration of these remains a separate gate."
        ],
        "articles": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = inventory(args.root.resolve())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "articles"},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
