# Optional OCR diagnostics (#163)

The routine editorial process is defined in [TRANSLATION_WORKFLOW.md](TRANSLATION_WORKFLOW.md).
As of 2026-12-13, corpus-wide diagnostics are research tools only. They are
not a prerequisite for correcting a page and must not run on manuscript pushes.

The former 37.5 MB triage and 8.4 MB review queue are removed from the current
tree; previous versions remain in Git history. Their scripts now default to
the ignored `workspace/tmp/ocr-triage/` directory. Generated results may be
discarded after use. Actual EN/FR corrections, source evidence and unresolved
editorial questions remain in their existing ledgers.

The optional `isbe-clean-ocr-triage.yml` workflow is manual only, has read-only
repository permissions, and never commits reports or navigation updates. Its
intermediate volume artifacts expire after one day; the completed job exposes
a compact summary rather than archiving the consolidated dumps. Detailed
diagnostics can be reproduced locally in the temporary directory if needed.

The old exact-candidate image-access workflow is retired. Its research script
and tests remain available for local use after generating temporary triage
and queue data. Routine review opens the actual facsimile instead.

## Interpretation

The diagnostic compares current reconstructed English Markdown against the
embedded OCR of the five historical scans. It can suggest lexical differences
and candidate article boundaries. OCR noise, neighboring text and incomplete
boundaries can distort its scores. Greek/Hebrew, punctuation, formatting,
references, illustrations and printed-only material still require inspection
of the image. No score, exact Latin candidate or generated queue constitutes
documentary approval.
