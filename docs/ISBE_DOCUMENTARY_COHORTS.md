# Documentary collation cohorts

Run from the migration branch:

    python -m scripts.prepare_isbe_documentary_cohorts --output /tmp/isbe-documentary-queue.json

The default 20-page budget is a scheduling choice, not a source boundary. The five volumes are partitioned in physical page order, never crossing a known scan gap. Every available page occurs in exactly one cohort, including unassigned pages. Every canonical article has its own independent reconciliation row, even when it has no OCR candidate. Observed boundaries can span cohorts. Independent units and unresolved regions remain visible. The queue derives progress from the active append-only page observations, identifies the first incomplete page cohort, and never promotes whole-page inspection or OCR coverage to a documentary clean approval. A complete visual sweep alone is insufficient: article text, references, notes and structure must still be compared, corrected if necessary, and approved through separate evidence.

The queue is disposable and reproducible; ledger and source pins are durable. Keep a fixed page budget for stable cohort identities; rerun after observation revisions. The missing folios remain explicit, outside the count of available physical pages. No historical text, observation or approval is added by creating a queue.
