# Research visual access

The connector cannot read binary PDF files. This branch-only workflow renders exact SHA-256-pinned originals in GitHub Actions and emits ordered chunked base64 image data with dimensions and SHA-256. Read the actual reconstructed image, verify its digest and keep the original physical page locator in every observation. An inspection at preview resolution is suitable for layout and material classification; use lossless detail at 300 dpi for textual comparison. Never infer approval from a successful render or from OCR.

Update workspace/witnesses/print/visual-request.json with a volume string, sorted unique physical pages (1–20 per request), and mode preview or detail. Preview uses 144 dpi JPEG and groups up to four pages; detail uses 300 dpi lossless PNG one page per job. No image files are added to Git. The public research branch already retains the underlying facsimiles; logs are research derivatives, not a release or a blanket rights clearance.

Initial transport proof: run 47109989668 and job 144265866505 returned four directly inspectable images, with all four decoded SHA-256 values independently matched to CI receipts. The next request covers volume I pages 5–20. Do not mark the first cohort complete until the remaining pages are actually inspected.
