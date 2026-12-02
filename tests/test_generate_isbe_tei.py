"""Generation uses exact target slots and preserves canonical references."""
import tempfile
import unittest
from pathlib import Path

from scripts.generate_isbe_tei import restore_target_article, reviewed_header
from scripts.isbe_translation_jsonl import render, slots
from scripts.migrate_isbe_manuscripts import record
from scripts.validate_translation_identity import read_body, TEI
from tests.test_export_tei_markdown_corpus import specimen


class GenerationTests(unittest.TestCase):
    def test_target_article_keeps_original_structure(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "source.xml"
            specimen(path)
            _, body = read_body(path)
            original = body[0]
            row = record(original)
            md = render(row, ["French " + s[2] for s in slots(row)])
            target = restore_target_article(original, row, md)
            self.assertEqual([(n.tag,n.attrib) for n in original.iter()],
                             [(n.tag,n.attrib) for n in target.iter()])
            self.assertEqual(next(target.iter(TEI+"ref")).text, "Joh 1:1")
            self.assertEqual(next(target.iter(TEI+"foreign")).text, "λόγος")
            self.assertIn("French ", "".join(target.itertext()))

    def test_unreviewed_target_header_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "source.xml"
            specimen(path)
            tree, _ = read_body(path)
            with self.assertRaises(ValueError):
                reviewed_header(tree, path, {})


if __name__ == "__main__":
    unittest.main()
