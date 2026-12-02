import unittest
from scripts.isbe_documentary_followup import compare_fragment, unique_node
from xml.etree import ElementTree as ET

class FollowupTests(unittest.TestCase):
    def test_exact_replacement(self):
        self.assertEqual(compare_fragment("here new phrase.", "old phrase", "new phrase")["status"], "exact_replacement_present")
    def test_old_and_ambiguous(self):
        self.assertEqual(compare_fragment("old phrase", "old phrase", "new phrase")["status"], "exact_old_reading_present")
        self.assertEqual(compare_fragment("old phrase new phrase", "old phrase", "new phrase")["status"], "ambiguous_or_different_reading")
        self.assertEqual(compare_fragment("new phrase new phrase", "old phrase", "new phrase")["status"], "ambiguous_or_different_reading")
    def test_no_substring_approval(self):
        self.assertEqual(compare_fragment("word added", "word", "word added")["status"], "overlapping_strings_manual_review")
    def test_missing_and_duplicate_id(self):
        a = ET.fromstring('<p><ref xml:id="a"/><ref xml:id="a"/></p>')
        with self.assertRaises(ValueError):
            unique_node(a, "a")
        with self.assertRaises(ValueError):
            unique_node(a, "b")
