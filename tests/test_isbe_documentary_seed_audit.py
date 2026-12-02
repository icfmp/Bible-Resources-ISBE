import unittest
from xml.etree import ElementTree as ET
from scripts.isbe_documentary_seed_audit import body_blocks, recovery_comparison, script_counts

class DocumentaryComparisonTests(unittest.TestCase):
    def article(self, body):
        return ET.fromstring('<div xmlns="http://www.tei-c.org/ns/1.0"><head type="index">KEY</head>'+body+'</div>')

    def test_exact_visible_redirect_preserves_tail(self):
        article = self.article('<p>See <ref target="#a">OTHER</ref>.</p>')
        result = recovery_comparison(article, {"kind":"redirect","approved_printed_paragraph":"See OTHER."})
        self.assertTrue(result["exact_visible_body_blocks_match"])
        self.assertEqual(result["current_reference_count"], 1)

    def test_punctuation_and_structure_not_silently_normalized(self):
        article = self.article('<p>A.</p><p>B</p>')
        self.assertFalse(recovery_comparison(article, {"kind":"prose","approved_blocks":["A","B"]})["exact_visible_body_blocks_match"])
        self.assertFalse(recovery_comparison(article, {"kind":"prose","approved_blocks":["A. B"]})["exact_visible_body_blocks_match"])

    def test_scripts_are_diagnostic_only(self):
        self.assertEqual(script_counts(self.article('<p>α א ب</p>')), {"greek":1,"hebrew":1,"arabic":1})
        self.assertEqual(body_blocks(self.article('<p>A</p>')), ["A"])

if __name__ == "__main__":
    unittest.main()
