# ISBE Markdown-first editorial workflow (migration candidate)

Tracking: #163. No production cutover until all migration gates pass.

## Routine source review - decision of 2026-12-13

Work in print order on a small page batch. Start with the existing local PDF
text layer and the current English Markdown. Use the facsimile to confirm each
correction and to check Hebrew, Greek, and unclear structure. Reuse an existing
render and open a cropped region when extra detail is needed. When registering
a new page, use its exact locator from the canonical extraction receipt. Keep
existing article identities and French drafts.

1. Produce a short, temporary list of actionable discrepancies for the current
   batch: article/block, printed page, current text, proposed correction.
   An OCR discrepancy is a suggestion to inspect, not an established error.
2. Check each suggestion against the image, apply confirmed changes to English
   and the corresponding existing French passage, and run targeted controls.
3. Commit corrected manuscripts together with the existing correction evidence.
   Retain only unresolved editorial questions and a compact next-page checkpoint.
4. Discard resolved diagnostic lists and continue. Report progress to the owner
   every 100 newly read pages, distinguishing first reading from final approval.

Do not regenerate corpus-wide OCR triage or a global review queue after each
correction. Do not retain diagnostic dumps or thousands of speculative future
batches in Git. Original witnesses, actual corrections, their provenance and
unresolved readings remain durable.


- The original digital witness is preserved unchanged; `sources/markdown-original/` contains reading Markdown and paired exact source maps.
- The baseline English TEI is pinned at SHA-256 `5df8a6d1311e3f5a83a6d961c6e09c27e042b0c68b4a9da54cb98821cb878d2c`. Read and compare against `editions/en/classic/<article-id>.md`. The packet generator and validator replay the correction ledger, verify the manuscripts and maps, and require current documentary evidence for retained corrections.
- Edit candidate Markdown as `<article-id>.md` in the French working directory. Preserve all original block/inline anchors and the original source ID. Use a separate draft directory for checkpoints during migration to keep the retained `editions/fr/` manuscripts available for documentary replay.
- Prepare reusable packets from a clean checkout before editing drafts. Run `python3 -m scripts.isbe_markdown_editorial prepare --cache "$ISBE_WORK/packets" --editorial "$ISBE_WORK/progress"`, with `ISBE_WORK` set to a separate local working directory and an empty packet destination. The cache index and exported progress carry `source_revision_sha256`, derived from the ordered active canonical English manuscript hashes. The historical receipt in `migration/SOURCE_PACKET_RECEIPT.json` identifies the original migration snapshot.
- Translate complete paragraphs in context, then meaningfully compare the whole target article with the clean English article. Preserve original theology, reference anchoring, notes, headings and bibliography. Record source anomalies separately.
- Plan cohorts by source words. Write completed articles to durable Git checkpoints during the cohort and save long articles at stable block boundaries. Record the article ID, source revision, last finished block and next action for a partial article. An article is complete after both passes and local controls. Keep the planned cohort boundary and use checkpoint frequency to limit recovery work.
- Prepare an evidence JSON with top-level `source_sha256`, `source_revision_sha256`, `language: fr`, and `articles`. Copy the two source pins from the active packet index. Each article must provide its canonical `article_id`, `source_markdown_sha256`, `target_markdown_sha256`, `translation_pass_completed: true`, `comparison_pass_completed: true`, and meaningful `comparison_notes` attesting work actually performed.
- Run `python3 -m scripts.isbe_markdown_editorial validate-cohort --drafts <draft-directory> --evidence <evidence.json> --report <receipt.json>`. It checks the source pin, exact source slots, target structure, immutable anchors, manuscript/evidence hashes and explicit attestations. It records translator-attested comparison and structural validation. After production cutover, commit the candidate manuscripts, evidence, receipt and active progression together on the translation branch. The validator uses `editions/fr/` when `--drafts` is omitted. The migration branch retains its original inventory and the documentary revision ledger.
- The exported progress snapshot distinguishes migrated first drafts, active correction versions, comparative evidence and independent review. The frozen `editorial/progress.json` and `editorial/anomalies.json` bind the original migration inventory, legacy flags and prior evidence.
- Do not reconstruct full TEI or compile SWORD during routine cohort work. Generate a complete candidate only once all manuscripts, non-article material and editorial reviews meet the final gates. Schema, content/identity, SWORD readback, real reader checks and explicit publication authorization remain mandatory.

The former JSON patches and workflows remain as frozen migration evidence until the new generation and regression gates pass. Do not mix the former checkpoint submission route with the new candidate workflow.
