# Durable visual page observations

The generated navigation index remains disposable. The durable ledger is editorial/documentary/pages.jsonl, pinned to the original source index and exact page receipt Git blob. Its first line is an immutable header; append one JSON object per observation. Never overwrite prior observations. A revision identifies the previous active observation for that page in supersedes (null on first observation).

Each observation records observation_id, observer, volume (string), physical page (1-based), original_sha256 and exact verified locator from navigation; inspection_notes describe actual visual inspection and limitations. printed_folio has status observed/absent/uncertain, literal label (null unless observed), and notes; do not infer folios from PDF page numbers. review_extent is partial or whole_page. Whole-page observations require coverage_notes attesting inspection of every region, including margins, captions, notes, tables and illustrations. Declare blank_page: true only for a visually inspected blank page.

Regions are listed in reading order: kind, unit_id, label, notes, bbox (normalized [left, top, right, bottom] of the displayed original page), starts and ends (explicit booleans marking observed boundaries). Split disconnected portions or columns into separate rectangles. Kinds: article (canonical ID), non_article (stable non_article:slug), printed_only (stable printed_only:slug, unmatched to digital inventory), unresolved (null ID, neither boundary certified). A page may contain several types. Record uncertain material rather than guessing. Classify independently placed figures, front/back matter, indexes and other units; material inside an article may remain attached to its article ID.

Run:

```sh
python -m scripts.validate_isbe_documentary_pages --report /tmp/documentary-pages.json
```

The report derives unit and page coverage, tracks revision chains, and conservatively counts complete observed article boundaries only with observed start/end, contiguous physical pages, whole-page attestations, no unresolved regions on those pages, and no known scan gap crossing. A wholly inspected blank page or a page carrying only separately identified non-article material may interrupt an article without breaking its textual span. Such pages retain their own coverage records. No OCR boundary is promoted automatically. The machine cannot verify visual attestations or geometric coverage from rectangles alone. Existing priority reports remain distinct evidence; no page observations are backfilled without actual page-wide review. No clean approval or French review is inferred. A source-correction and comparison ledger must bind exact source versions and evidence separately.

Initial ledger is empty intentionally; no new documentary collation has begun.
