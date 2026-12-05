import unittest
import pymupdf
from scripts.extend_isbe_navigation import apply_candidate
from scripts.isbe_clean_ocr_triage import measure, bounded_difference, historical_control, extract_region_text, observed_summary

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

    def test_bounded_missing_digital_words(self):
        r=bounded_difference("one two three four five", "one two missing phrase three four five")
        self.assertEqual(r["status"],"bounded_differences_detected")
        self.assertEqual(r["difference_counts"]["print_different_words"],2)
        self.assertEqual(r["difference_counts"]["source_different_words"],0)
        self.assertEqual(r["difference_spans"][0]["operation"],"insert")

    def test_bounded_extra_digital_words(self):
        r=bounded_difference("one two extra three four five","one two three four five")
        self.assertEqual(r["difference_counts"]["source_different_words"],1)
        self.assertEqual(r["difference_spans"][0]["operation"],"delete")

    def test_bounded_script_loss_is_not_exact(self):
        r=bounded_difference("one two three four five","one two three four five λόγος")
        self.assertTrue(r["script_count_difference"])
        self.assertEqual(r["status"],"bounded_differences_detected")

    def test_bounded_exact_not_approval(self):
        r=bounded_difference("one two three four five","One two three four five.")
        self.assertEqual(r["status"],"bounded_latin_exact_candidate")
        for field in ("structure_assessed","references_assessed","script_fidelity_assessed","punctuation_assessed"):
            self.assertFalse(r[field])

    def test_bounded_reordering_and_multiplicity(self):
        self.assertEqual(bounded_difference("one two three four five","two one three four five")["status"],"bounded_differences_detected")
        self.assertEqual(bounded_difference("one two three four five five","one two three four five")["status"],"bounded_differences_detected")

    def test_bounded_cost_limit(self):
        r=bounded_difference("one "*2001,"two "*2001)
        self.assertEqual(r["status"],"bounded_long_span_review")
        self.assertIsNone(r["difference_counts"])

    def test_historical_control_flags_baseline(self):
        r=historical_control("one two three four five","one two missing three four five",
                             "one two missing three four five")
        self.assertEqual(r["status"],"baseline_article_flagged")
        self.assertEqual(r["current_comparison_status"],"bounded_latin_exact_candidate")
        self.assertFalse(r["individual_defect_recall_assessed"])

    def test_historical_control_unflagged_baseline(self):
        r=historical_control("one two three four five","one two missing three four five",
                             "one two three four five")
        self.assertEqual(r["status"],"baseline_article_not_flagged")

    def test_historical_control_unresolved_and_normalization(self):
        self.assertEqual(historical_control("one two","one two three")["status"],
                         "baseline_extent_unresolved")
        self.assertEqual(historical_control("one two","One two.")["status"],
                         "revision_not_distinguishable_by_normalization")

    def test_historical_control_short(self):
        self.assertEqual(historical_control("one two","one three","one three")["status"],
                         "baseline_short_or_long_review")

    def test_extract_region_excludes_neighbor(self):
        with pymupdf.open() as doc:
            p=doc.new_page(width=200,height=200)
            p.insert_text((20,30),"selected words")
            p.insert_text((20,130),"neighbor words")
            self.assertIn("selected words",extract_region_text(p,[0,0,1,.5]))
            self.assertNotIn("neighbor",extract_region_text(p,[0,0,1,.5]))
            p.set_rotation(90)
            self.assertIn("selected words",extract_region_text(p,[.5,0,1,1]))
            self.assertNotIn("neighbor",extract_region_text(p,[.5,0,1,1]))

    def test_observed_summary_keeps_unscored_controls(self):
        rows=[{"historical_control":{"status":"baseline_extent_unresolved"},
               "observed_region_comparison":{"status":"observed_region_text_incomplete",
                                             "historical_control":None}},
              {"historical_control":None,"observed_region_comparison":None}]
        r=observed_summary(rows)
        self.assertEqual(r["observed_region_articles"],1)
        self.assertEqual(r["observed_region_revised_articles"],1)
        self.assertEqual(r["observed_region_historical_control_counts"],{})
