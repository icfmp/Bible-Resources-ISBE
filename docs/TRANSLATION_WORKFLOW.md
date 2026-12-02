# ISBE Markdown-first editorial workflow (migration candidate)

Tracking: #163. No production cutover until all migration gates pass.

- The original digital witness is preserved unchanged; `sources/markdown-original/` contains reading Markdown and paired exact source maps.
- The accepted cleaned English TEI remains the immutable structural template, SHA-256 `5df8a6d1311e3f5a83a6d961c6e09c27e042b0c68b4a9da54cb98821cb878d2c`. Read and compare against `editions/en/classic/<article-id>.md`.
- Edit `editions/fr/<article-id>.md` directly. Preserve all original block/inline anchors and the original source ID. Never edit generated XML.
- Source packets are a disposable transport/cache, not editorial authority. Retrieve the exact cache snapshot referenced in `migration/SOURCE_PACKET_RECEIPT.json`.
- Translate complete paragraphs in context, then meaningfully compare the whole target article with the clean English article. Preserve original theology, reference anchoring, notes, headings and bibliography. Record source anomalies separately.
- A cohort uses a measured source-word budget, with explicit partial checkpoints if interrupted. An article is complete only after both passes and local controls.
- Prepare an evidence JSON with top-level `source_sha256`, `language: fr`, and `articles`. Each article must provide its canonical `article_id`, `source_markdown_sha256`, `target_markdown_sha256`, `translation_pass_completed: true`, `comparison_pass_completed: true`, and meaningful `comparison_notes` attesting work actually performed.
- Run `python3 -m scripts.isbe_markdown_editorial validate-cohort --evidence <evidence.json> --report <receipt.json>`. It checks the source pin, exact source slots, target structure, immutable anchors, manuscript/evidence hashes and explicit attestations. It does not certify translation quality or independent review. Commit the manuscripts, evidence, receipt and updated progression together after actual editorial work.
- `editorial/progress.json` distinguishes migrated first drafts, comparative evidence and independent review. `editorial/anomalies.json` retains legacy flags verbatim and references prior evidence by hash. Nine unchanged legacy slots are flagged, not corrected or approved.
- Do not reconstruct full TEI or compile SWORD during routine cohort work. Generate a complete candidate only once all manuscripts, non-article material and editorial reviews meet the final gates. Schema, content/identity, SWORD readback, real reader checks and explicit publication authorization remain mandatory.

The former JSON patches and workflows remain as frozen migration evidence until the new generation and regression gates pass. Do not mix the former checkpoint submission route with the new candidate workflow.
