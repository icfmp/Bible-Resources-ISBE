# Clean English OCR triage and navigation v2 (#163)

The heading-local retry succeeded (47143528783), adding 10 candidate
ranges for 7,898 total; 567 hinted and 915 unhinted remain. There are
468 partial context groups. Keep article-navigation.json frozen, since
the heading-local report binds its exact digest. The v2 index incorporates
only receipt-verified new ranges and preserves partial contexts.

The five-volume triage reconstructs current English from the verified
Markdown/revision repository (not the original CrossWire text), compares
normalized Latin fourgram multiplicity against the whole candidate page
context, and binds every result to the clean Markdown hash and witness
digest. This is a risk ranking only. Neighboring material can inflate
recall; OCR errors and tokenization can depress it. Unlocated or partial
articles are explicitly not scored, and short/empty bodies need visual
review. Greek/Hebrew, punctuation, formatting, images, omissions in the
digital text and printed-only material require actual visual collation.
No source correction or approval is inferred. No publication.

## Bidirectional difference pilot (schema 2)

Reuse the same embedded OCR extraction and guarded consecutive-heading
alignment from the historical word-count audit. For spans with literal OCR
headings, no intervening detected article and no known folio gap, compare
ordered Latin tokens in both directions. Report insertion/deletion/replacement
token offsets, multiplicity, both fourgram recalls and Greek/Hebrew/Arabic
letter-count differences, with bounded alignment cost. Preserve the existing
whole-page context score for unresolved boundaries; it is not an omission
detector. No OCR prose is retained in the report.

An exact Latin candidate is NOT a clean approval: the OCR can omit material,
normalize punctuation or misread scripts; counts do not verify script
identity, and layout, references and non-article material remain separate.
The pilot must be qualified against attested pre-correction cases and an
independent sample before any change to documentary approval gates. The
existing comparison ledger and atomic EN/FR correction pipeline are unchanged.
