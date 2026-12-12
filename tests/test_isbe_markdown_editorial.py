"""Local checks reject absent, stale or structurally corrupted evidence."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts.isbe_markdown_editorial import (
    SOURCE_SHA256, active_context, active_progress, source_revision,
    validate_article, validate_cohort,
)
from scripts.isbe_translation_jsonl import render, slots
from scripts.migrate_isbe_manuscripts import record, english_markdown
from scripts.validate_translation_identity import read_body
from tests.test_export_tei_markdown_corpus import specimen


class LocalEditorialTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        path = Path(self.temp.name) / "source.xml"
        specimen(path)
        _, body = read_body(path)
        self.article = body[0]
        self.row = record(self.article)
        self.clean = english_markdown(self.article, self.row).encode()
        self.target = render(self.row, ["French " + s[2] for s in slots(self.row)]).encode()
        self.evidence = {
            "article_id": self.row["article_id"],
            "source_markdown_sha256": hashlib.sha256(self.clean).hexdigest(),
            "target_markdown_sha256": hashlib.sha256(self.target).hexdigest(),
            "translation_pass_completed": True, "comparison_pass_completed": True,
            "comparison_notes": "Synthetic regression fixture; no real editorial certification.",
        }

    def tearDown(self):
        self.temp.cleanup()

    def test_exact_local_structure_and_separate_review_state(self):
        result = validate_article(self.article, self.row, self.clean, self.target, self.evidence)
        self.assertEqual(result["structural_check"], "passed")
        self.assertEqual(result["independent_editorial_review"], "not_performed")
        self.assertFalse(result["publication_permitted"])

    def test_missing_comparison_rejected(self):
        self.evidence["comparison_pass_completed"] = False
        with self.assertRaises(ValueError):
            validate_article(self.article, self.row, self.clean, self.target, self.evidence)

    def test_stale_evidence_rejected(self):
        with self.assertRaises(ValueError):
            validate_article(self.article, self.row, self.clean, self.target + b"\n", self.evidence)

    def test_changed_anchor_rejected_even_with_fresh_hash(self):
        corrupt = self.target.replace("⟦ISBE:KEEP:".encode(), "⟦ISBE:BAD:".encode(), 1)
        self.evidence["target_markdown_sha256"] = hashlib.sha256(corrupt).hexdigest()
        with self.assertRaises(ValueError):
            validate_article(self.article, self.row, self.clean, corrupt, self.evidence)


@unittest.skipUnless(Path("editorial/corrections/maps/isbe-413b804d23ddfae4dfcf.json").is_file(),
                     "Retained AALAR revision is available only on the migration branch")
class RevisedCohortTests(unittest.TestCase):
    def test_corrected_manuscript_validates_and_frozen_source_hash_is_stale(self):
        root = Path(".")
        article_id = "isbe-413b804d23ddfae4dfcf"  # AALAR
        context = active_context(root)
        state = context["states"][article_id]
        baseline_hash = context["inventory"][article_id]["source_markdown_sha256"]
        self.assertNotEqual(state["progress"]["source_markdown_sha256"], baseline_hash)
        source_pin = source_revision(active_progress(context))
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / f"{article_id}.md").write_text(state["french"], encoding="utf-8")
            article = {
                "article_id": article_id,
                "source_markdown_sha256": state["progress"]["source_markdown_sha256"],
                "target_markdown_sha256": state["progress"]["target_markdown_sha256"],
                "translation_pass_completed": True,
                "comparison_pass_completed": True,
                "comparison_notes": "Regression fixture for retained revisions.",
            }
            evidence = {"source_sha256": SOURCE_SHA256, "source_revision_sha256": source_pin,
                        "language": "fr", "articles": [article]}
            submitted = work / "evidence.json"
            report = work / "report.json"
            submitted.write_text(json.dumps(evidence), encoding="utf-8")
            validate_cohort(root, submitted, report, drafts=work)
            self.assertEqual(json.loads(report.read_text())["source_revision_sha256"], source_pin)
            article["source_markdown_sha256"] = baseline_hash
            submitted.write_text(json.dumps(evidence), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "stale two-pass evidence"):
                validate_cohort(root, submitted, report, drafts=work)


if __name__ == "__main__":
    unittest.main()
