# Integrated candidate assembly

The repository verifier is reused, including frozen article/manuscript hashes, source map replay and the validated page ledger. The independent-unit ledger is checked alongside it. Each historical unit event is reconstructed using its cited observation snapshot; deterministic per-event SHA-256 filenames under editorial/documentary/unit-revisions retain exact map and Markdown bytes even after a later reassessment. Unregistered or changed archive files fail verification.

prepare_complete_delta combines article revisions and independent-unit candidates into one candidate tree delta, checks full assembled article identity coverage and internal dictionary reference destinations, and returns the complete candidate XML in memory. It does not update the working tree or refs. The existing candidate_commit helper can stage the delta, subject to all remaining validation gates. New restored entries stay undrafted. Non-article units remain in the documentary archive.

Conservatively block full assembly whenever an article correction cites a superseded page observation; a dedicated reassessment event type is still needed to unblock this without silently overriding history. Independent units already support superseding events. The initial ledgers are empty; no actual observations or manuscript corrections are added by this implementation.

Remaining: official revised-candidate schema validation, native SWORD roundtrip, complete end-to-end pilot with artificial candidate data, image asset handling and explicit multi-entry order. Do not treat an assembled candidate as approved or publishable.
