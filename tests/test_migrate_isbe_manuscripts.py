"""Lossless migration regression tests for the existing TEI Markdown bridge."""
import tempfile
import unittest
from pathlib import Path

from scripts.migrate_isbe_manuscripts import (
    english_markdown, migrated_french, record, reconstruct_english,
)
from scripts.markdown_translation_bridge import compile_loaded_draft
from scripts.isbe_translation_jsonl import render, slots
from scripts.select_translation_pilot import stable_xml_fingerprint
from scripts.validate_translation_identity import read_body
from tests.test_export_tei_markdown_corpus import specimen


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        path = Path(self.tmp.name) / "source.xml"
        specimen(path)
        _, body = read_body(path)
        self.article = body[0]
        self.row = record(self.article)

    def tearDown(self):
        self.tmp.cleanup()

    def test_exact_english_reconstruction_and_negative_control(self):
        md = english_markdown(self.article, self.row)
        rebuilt = reconstruct_english(self.article, self.row, md)
        self.assertEqual(stable_xml_fingerprint(rebuilt), stable_xml_fingerprint(self.article))
        with self.assertRaises(ValueError):
            reconstruct_english(self.article, self.row, md.replace("In the ", "In a ", 1))

    def test_legacy_and_existing_french_roundtrip(self):
        source_slots = slots(self.row)
        translated = ["French " + value for _, _, value in source_slots]
        md = render(self.row, translated)
        patch, _ = compile_loaded_draft(self.row, self.article, md)
        article = patch["articles"][0]
        self.assertEqual(migrated_french(self.article, self.row, article), md.encode())
        self.assertEqual(migrated_french(self.article, self.row, article, md.encode()), md.encode())
        with self.assertRaises(ValueError):
            migrated_french(self.article, self.row, article, md.replace("French ", "Changed ", 1).encode())

    def test_legacy_identical_target_requires_explicit_review_flag(self):
        source_slots = slots(self.row)
        md = render(self.row, ["French " + value for _, _, value in source_slots])
        patch, _ = compile_loaded_draft(self.row, self.article, md)
        legacy = patch["articles"][0]
        unit = legacy["units"][0]
        unit["target"] = unit["source"]
        with self.assertRaises(ValueError):
            migrated_french(self.article, self.row, legacy)
        flags = []
        migrated = migrated_french(self.article, self.row, legacy, migration_flags=flags)
        rebuilt, _ = compile_loaded_draft(self.row, self.article, migrated.decode())
        rebuilt_unit = rebuilt["articles"][0]["units"][0]
        self.assertEqual(unit["target"], rebuilt_unit["target"])
        self.assertEqual(unit["action"], "translate")
        self.assertEqual(rebuilt_unit["action"], "preserve")
        self.assertEqual(len(flags), 1)
        self.assertTrue(flags[0]["editorial_review_required"])

    def test_lost_reference_marker_rejected(self):
        md = english_markdown(self.article, self.row)
        start = md.index("⟦ISBE:KEEP:")
        end = md.index("⟧", start)
        with self.assertRaises(ValueError):
            reconstruct_english(self.article, self.row, md[:start] + md[end + 1:])


if __name__ == "__main__":
    unittest.main()
