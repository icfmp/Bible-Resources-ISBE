# Heading-local residual review (#163)

The consolidated index has 7,888 candidate intervals and 1,492 unresolved
articles, including 577 with heading hints. The prior navigation run and
canonical CI passed. Instead of relaxing global title matching, this pass
uses the existing exact heading coordinates and compares the local OCR body
up to the next existing physical heading, with explicit ordered start/end
and body coverage requirements. Short bodies require a unique exact match.
Empty, ambiguous, long or gap-guarded entries remain unresolved. Every
hinted entry also receives bounded partial review context, grouped by
physical page range for efficient human/AI visual review, never a claim of
complete extent. The output is pinned to the consolidated report; only
verified candidate receipts are retained. Earlier reports and source
manuscripts remain unchanged. After the run, assess yield and evidence,
then integrate additional candidates into navigation separately.
