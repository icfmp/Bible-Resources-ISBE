# Repository-level correction preparation

verify_repository checks exact frozen TEI SHA-256, Git blob pins for migration receipt and frozen editorial progress/anomalies, all 9,380 article identities/fingerprints, 5,436 target identities/hashes, current English/French/map inventory, actual documentary ledger and replayed correction events. Unregistered manuscript changes or added drafts fail closed. Active progress is derived from the frozen baseline plus events; legacy flags remain intact.

revised_xml rebuilds the full parsed TEI from the verified states, retaining all unrelated nodes and article IDs. This is not yet revised-corpus TEI schema/SWORD validation.

prepare_repository_delta supplies the complete delta to candidate_commit. The latter requires a clean working tree and exact expected HEAD, uses an isolated temporary Git index, verifies the changed-path set and exact tree blobs, and creates a single candidate commit object with the correct parent. It does NOT update any branch ref. The caller must not advance a ref until editorial evidence and all remaining technical gates have passed. Tests exercise isolated Git creation and the actual corpus inventory; no real source edits.

Remaining gates: structural/protected reference edits and non-article units, final revised corpus schema/SWORD validation and real-source non-editorial end-to-end correction pilot. No production corrections permitted yet.
