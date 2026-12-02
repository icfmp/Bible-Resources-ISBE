# Historical witness research index (ISBE 1915)

Tracking: #163. The five source facsimiles and their SHA-256/page counts are
pinned in `workspace/witnesses/print/1915-volume-witnesses.json`. The source
PDFs are research-only pending rights clearance. No original or extracted PDF
bytes are committed or uploaded as workflow artifacts.

The new locator reuses the established two-column bbox layout, monotonic
heading alignment and interleaved-print-heading guard. It links the exact
original/clean TEI article IDs, not translated headwords. It records all
9,380 identities, including explicit unresolved entries. A provisional
interval requires immediately consecutive, guarded source heading candidates.
The next heading's whole page is included so shared boundary pages are
never cropped. An isolated heading yields a context-page extract only.
No heading means no extract; the index never guesses a missing article end.
OCR location does not establish that an article is complete or visually
verified. Pages not assigned to an excerpt (including possible front/back
matter) are explicitly listed per volume; independent material remains
to be indexed. No printed folio number is guessed from the PDF index.
The visually documented volume V scan gap (printed folios 2887–2888,
between PDF pages 78 and 79) is retained; overlapping intervals cannot be
treated as whole-article candidates.

Like MHCC's PDF extraction workflow, PyMuPDF copies full original pages
and checks page geometry, rotation, 72-dpi raster and extracted text on
readback. Identical page intervals share an excerpt. The CI verifies every
distinct available extract in temporary storage and retains only JSON
evidence. That is technical page-copy verification, not visual inspection
of article boundaries or textual collation. The original source SHA-256
and all five volume hashes must match. A merged index records statuses
and unassigned pages; document unresolved cases before clean validation.

To recreate local private research extracts, install Poppler and PyMuPDF
1.26.5, acquire the exact pinned PDF, then run:

```sh
python -m scripts.isbe_pdf_witness volume --volume 1 --pdf /private/volume-1.pdf --report /private/volume-1.json --extract-dir /private/isbe-extracts
```

Keep PDFs outside the repository. The index and code are not permission to
redistribute scans or to resume French production. Documentary comparison
and unresolved boundaries, missing leaves, independently identified
non-article material, rights, and the two-pass pilot are separate gates.
