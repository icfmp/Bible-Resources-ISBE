# Supplemental prose anchors (#163)

Adapt the MHC start/end exact seven-word anchor method and its parallel
collection workflow to the existing ISBE two-column OCR and PDF extraction.
Use the MHCC whole-page extraction/identity principle, already implemented
in ISBE's copy_and_verify. The pinned original TEI and PDF bytes are unchanged.
Run five volumes independently, then check all 9,380 identities and retain
only the candidate report. Existing page access already covers every available
physical page; new candidate intervals can be retrieved through those locators.

The supplemental report does not replace the heading index or the visual
ledger. Short articles, repeated OCR phrases, conflicting headings and known
scan gaps remain unresolved. The first run is a pilot on the real corpus:
inspect yield and false matches, including short entries and reordered printed
headings, before promoting any candidate to an authoritative boundary. Whole
neighbor pages are intentionally included. No editorial validation, source
correction, French translation or publication follows automatically.
