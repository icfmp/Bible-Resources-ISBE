# Markdown-first v3 migration — checkpoint 1

Tracking: #163. Frozen parent: `cd2a833cd4a4d914c116567f1e42ed8f506ac27c`. The original French branch remains untouched; resume only after the migration gates have passed.

## Initial inspection (2026-12-02)

- The pinned corrected historical TEI and the reusable Markdown exporter already exist. Reuse `scripts/export_tei_markdown_corpus.py`, `scripts/translation_markdown_layout.py`, `scripts/markdown_translation_bridge.py` and the existing identity/reader validators.
- The frozen tree contains 638 French batch files, plus the separate pilot, and 4,450 working Markdown files. The progress registry records 5,436 structural drafts; the difference of 986 is provisional until the exact patch inventory is reconstructed.
- Five printed volumes are already identified and pinned in `workspace/witnesses/print/1915-volume-witnesses.json`; page extraction and rights checks remain pending. The published English master is not an exhaustive facsimile collation.
- Do not use the generated French reading copies as editable manuscripts; use the reversible TEI bridge. The existing compact checkpoints reconstruct TEI after each submission; the intended workflow uses local per-article checks, and generates complete TEI/SWORD at edition-level gates.
- The MHC reference uses reversible slots, a pinned classic English edition, source-packet caches and two editorial passes. Retain the ISBE-specific structural markers where necessary.

## Current gate

The read-only inventory script and branch-only CI workflow are introduced in this checkpoint to reconcile all legacy and current patches against the pinned source. A CI artifact is evidence only after the run succeeds; it is not durable manuscript migration or editorial approval. Record the verified run and inventory in #163 before proceeding to extraction and lossless manuscript conversion.

No source text, existing manuscript, patch, review, release or progress cursor is changed. No deletion, cutover, publication or new translation is authorized.
