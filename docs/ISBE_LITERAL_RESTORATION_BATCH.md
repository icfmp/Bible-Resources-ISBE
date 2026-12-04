# Batched visual literal restoration (#163)

The first two corrections (AALAR and ABADIAS) were retained at 80be636
after the candidate gate, RELAX NG, all tests and replay succeeded.
Packet run 47311233569 generated 44 additional complete short-entry
images across the observed physical pages. The explicit request covers
these 44 plus the earlier ABACUC and ABAGARUS crops: 46 articles,
58 literal substitutions. No OCR-derived editorial approval.

The request records exact visually read English and corresponding French
before/after strings and original image/source pins. The generic helper
re-renders each crop and verifies its hash, groups multiple edits within
the same slot, and preflights every article independently using the existing
revision planner. Rejected requests are explicitly reported; the accepted
subset still passes the full cohort gate and all tests before a single
fast-forward commit. No new translations or complete approvals. Unresolved
Hebrew/transliteration readings, protected references (including ABEL (2)
and ABIASAPH), heading layout and normalization remain separately listed.
