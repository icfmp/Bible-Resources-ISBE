# Article correction evidence reassessment

The append-only evidence-reassessments.jsonl ledger binds a reaffirmation to the exact historical correction event digest, article ID, complete ordered observation-prefix digest, explicit comparison notes and reviewer. The original source and French correction receipts remain unchanged. The existing per-change evidence validator checks replacement evidence against the exact correction and active observations at the recorded snapshot. Later supersession makes it stale again.

The combined candidate assembler accepts optional reassessment proposals, stages the new ledger atomically with other candidate changes, and blocks stale evidence. This first mechanism supports only reaffirming the same correction; conflicting readings require a further documented correction and explicit adjudication. It does not certify documentary truth, mark a translation as reviewed or approve publication. No real reassessment has been recorded.
