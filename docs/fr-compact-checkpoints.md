# Compact French ISBE editorial checkpoints

The corrected English TEI, staged queue, Markdown bridge and existing patch format remain authoritative. The editor sends only French prose keyed by original block number, with one string for a single mutable slot or a list of strings for multiple slots. Immutable anchors and exact source text are generated automatically. For a genuinely unchanged name, signature or wording, supply an explicit reason instead of repeating it.

Submit one new JSON file in `workspace/translations/isbe-1915/fr/incoming/` per push (unique filename). Schema:

```json
{
  "schema_version": 1,
  "source_sha256": "5df8a6d1311e3f5a83a6d961c6e09c27e042b0c68b4a9da54cb98821cb878d2c",
  "progress": "WAVE03_PROGRESS.json",
  "round": "round-005",
  "start_line": 61,
  "articles": [
    {
      "article_id": "original ID from the source queue",
      "blocks": {
        "1": "French heading",
        "2": ["French text before an anchor", "French text after an anchor"],
        "3": {"keep": "Unchanged author signature"}
      },
      "flags": ["Source-witness issue requiring independent review"]
    }
  ]
}
```

This example is illustrative, not a valid translation of line 61. Omit blocks with no mutable slots. Keep every editable block and slot in its original order. Use French biblical names, preserve all meaning, record source corruptions; never fabricate the missing wording. No machine translation is performed by the script.

The workflow checks the current queue cursor and whole-article 60,000-word plan; rejects stale requests, duplicates, partial articles, and attempts to cross the cohort boundary. It restores the source whitespace boundaries, delegates to `compile_group`, then independently reconstructs canonical TEI with `apply`. Only after both pass does it update the working manuscripts, canonical batch and progress registry in a non-forced bot commit. The input commit is not a completed translation. The bot push does not normally trigger further GitHub Actions; the workflow itself performs canonical validation before committing. Editorial review, issue checkbox acceptance and publication remain separate.

Prefer submitting all remaining articles of a cohort together. For interruption recovery, a complete-article subset may be submitted, recorded explicitly as partial. Do not start a later checkpoint until the previous generated commit is verified. A failed input stays in Git history; submit a corrected request with a new filename (same cursor) rather than editing the source or advancing the progress. Issue reconciliation is performed after verifying the generated commit. No PR until all French first drafts are complete.
