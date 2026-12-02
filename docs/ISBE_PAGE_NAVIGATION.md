# Page-first witness navigation

The page-access receipt committed at 8fb0007 provides all 3,715 available physical pages, including 1,513 previously uncovered pages in 364 new excerpts. The GitHub Actions run 46978627031 verified the supplemental bytes before pushing; run 46978626627 passed canonical TEI P5 checks. The two missing printed folios 2887–2888 in volume V remain unresolved.

Generate the disposable navigation index from the retained receipts:

```sh
python -m scripts.index_isbe_page_navigation --output /tmp/isbe-page-navigation.json
```

The cache maps each original PDF page to its verified excerpt/local page and every existing OCR article candidate, and each canonical article back to its candidate pages. The script checks source/index pins, volume and page coverage, article identity/status counts, locator geometry, and reciprocal links. It does not infer a printed folio or an article's complete extent from a heading-only locator. Unassigned pages remain unclassified, not automatically non-article material.

All page-review and non-article classification states are deliberately unset; earlier risk-selected reports are retained as separate evidence, not silently counted as reviewed pages. Future documentary collation must record visually identified start/end positions (including shared pages and columns), printed folios, non-article units and unresolved printed-only articles separately from this generated candidate index. This index is not a review ledger and cannot overwrite later verified observations. No manuscript changes or publication are implied.

The upstream status count of 5,743 provisional intervals includes three gap-guarded intervals whose `whole_article_candidate` flag is false. Preserve the status and the explicit guard separately; the count of whole-article candidates is 5,740, not 5,743. This is a general guard rule, not an article-specific override.
