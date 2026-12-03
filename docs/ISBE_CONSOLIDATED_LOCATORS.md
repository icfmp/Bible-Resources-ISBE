# Consolidated article navigation (#163)

All three new locator runs passed (1,930 prose + 193 structural + 25
residual intervals) and canonical CI passed. 7,888 distinct candidate
intervals; 1,492 unresolved. The new consolidated navigation report
does not modify the original index or its pinned observation ledger.

Run:
    python -m scripts.consolidate_isbe_locators build
    python -m scripts.consolidate_isbe_locators extract --article STABLE_ID --output /tmp/isbe-witness-unit

The index associates stable Markdown article IDs with physical PDF
page locators, candidate origin, reverse page links, and existing visual
observation status. It preserves heading-only hints separately and lists
unresolved IDs. Complete observed boundaries are not inferred from OCR,
and non-article material is not inferred from pages with no candidate.
A sample retrieval per available method/volume verifies page-copy
geometry, raster and text against the pinned source. Only receipts and
index are retained; temporary PDFs remain outside the repository.
The missing folios 2887–2888 remain blocked. No source or French changes.
