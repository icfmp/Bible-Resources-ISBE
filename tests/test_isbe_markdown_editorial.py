"""Local checks reject absent, stale or structurally corrupted evidence."""
import hashlib
import tempfile
import unittest
from pathlib import Path

from scripts.isbe_markdown_editorial import validate_article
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


if __name__ == "__main__":
    unittest.main()
