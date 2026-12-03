import unittest
from scripts.extend_isbe_navigation import apply_candidate
from scripts.isbe_clean_ocr_triage import measure

class TriageTests(unittest.TestCase):
    def test_exact_context(self):
        self.assertEqual(measure("a b c d e".split(),"x a b c d e y".split())["fourgram_recall"],1)
    def test_multiplicity(self):
        self.assertLess(measure("a b c d a b c d".split(),"a b c d".split())["fourgram_recall"],1)
    def test_short(self):
        self.assertIsNone(measure(["a"],["a"])["fourgram_recall"])
    def test_empty(self):
        self.assertIsNone(measure([],["a"])["fourgram_recall"])
    def test_overlay(self):
        row={"volume":"1","candidate_method":None,"candidate_interval":None,
             "baseline_gap_guard":False,"observed_pages":[]}
        nav={"volumes":{"1":{"pages":{"1":{"locator":{"file":"a.pdf","local_page":1}}}}}}
        c={"first_page":1,"last_page":1,"extract_sha256":"a"}
        with self.assertRaises(ValueError):
            apply_candidate(row,c,nav,{})
        apply_candidate(row,c,nav,{(1,1):"a"})
        self.assertEqual(row["candidate_method"],"heading_local")
        with self.assertRaises(ValueError):
            apply_candidate(row,c,nav,{(1,1):"a"})
