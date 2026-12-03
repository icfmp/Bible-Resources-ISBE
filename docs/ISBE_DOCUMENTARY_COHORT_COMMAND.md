# Documentary cohort candidate command

Use a JSON batch containing cohort_id (from the fixed 20-page queue), observations, article_proposals, independent_proposals, reassessment_proposals and comparison_proposals (arrays, possibly empty). The batch must be nonempty. New observations are restricted to the chosen physical cohort; each other proposal must cite at least one actual region in that cohort, while evidence may span pages in other cohorts.

    python -m scripts.stage_isbe_documentary_cohort --batch /tmp/cohort.json --expected-head "$(git rev-parse HEAD)" --output /tmp/isbe-cohort-candidate

The command verifies the committed repository, stages observations and all dependent source/French corrections, independent units, reassessments and comparisons as one in-memory delta, and reconstructs the complete TEI. A stale correction or stale independent unit blocks candidate assembly; reassess it in the same batch. Comparison records refer to the revised source/target pins, not the pre-correction version. The isolated Git candidate is read back byte-for-byte; no working-tree or branch changes occur. Run full technical checks before any authorized ref update. No inferred editorial validation. Independent-unit comparisons are still separate from canonical article comparison records.

The full-corpus synthetic pilot now uses this exact command's preparation library and includes a fictitious comparison record bound to the fictitiously corrected English and French version. No synthetic data is pushed, and only technical diagnostics are retained.
