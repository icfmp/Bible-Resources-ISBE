import unittest
import pymupdf
from scripts.extend_isbe_navigation import apply_candidate
from scripts.isbe_clean_ocr_triage import measure, bounded_difference, historical_control, extract_region_text, observed_summary, literal_slot_controls

from scripts.isbe_reocr_qualification import paired_rows, summary as reocr_summary

from scripts.isbe_clean_review_queue import sample_exact, review_batches, reference_inventory
from scripts.isbe_clean_ocr_triage import orthographic_screen, opening_stress_hyphen
from scripts.isbe_clean_ocr_triage import seal_volume, retained_volume, verify_volume_seal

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

    def test_literal_controls_local_contrast(self):
        old="the word missing here is not correct"
        new="the word restored here is not correct"
        for printed,status in [
            ("title "+new+" end","corrected_pattern_only"),
            (old,"old_pattern_only"),
            (old+" "+new,"both_patterns"),
            ("unrelated OCR error","neither_pattern"),
            (new+" "+new,"ambiguous_repeat"),
            ("","empty_region_text")]:
            self.assertEqual(literal_slot_controls(old,new,[printed])[0]["status"],status)

    def test_literal_controls_preserve_scripts_punctuation(self):
        self.assertEqual(literal_slot_controls("one word here","one λόγος here",
                         ["one λόγος here"])[0]["status"],"corrected_pattern_only")
        self.assertEqual(literal_slot_controls("one word. here","one word here",
                         ["one word here"])[0]["status"],"corrected_pattern_only")
        self.assertEqual(literal_slot_controls("one word","one  word",
                         ["one word"])[0]["status"],"normalized_equal")

    def test_literal_controls_require_shared_context(self):
        self.assertEqual(literal_slot_controls("old","new",["new"])[0]["status"],
                         "insufficient_shared_context")

    def test_literal_controls_multiple_regions(self):
        self.assertEqual(literal_slot_controls("one old word","one new word",
                         ["one old word","one new word"])[0]["status"],"both_patterns")

    def test_paired_reocr_controls_keep_all_outcomes(self):
        old=[{"group_index":0,"status":"neither_pattern"},
             {"group_index":1,"status":"structural_not_assessed"}]
        new=[{"group_index":0,"status":"corrected_pattern_only",
              "region_matches":[{"before":0,"after":1}]},
             {"group_index":1,"status":"structural_not_assessed"}]
        rows=paired_rows(old,new)
        self.assertEqual(reocr_summary(rows)["controls"],2)
        self.assertEqual(reocr_summary(rows)["status_counts"],
                         {"corrected_pattern_only":1,"structural_not_assessed":1})
        with self.assertRaises(ValueError):
            paired_rows(old,new[:1])
        with self.assertRaises(ValueError):
            paired_rows(old,list(reversed(new)))

    def test_exact_review_sample_stable_and_stratified(self):
        rows=[{"article_id":str(v)+":"+str(i),"volume":str(v),
               "bounded_comparison":{"status":"bounded_latin_exact_candidate"}}
              for v in range(1,6) for i in range(9)]
        rows.append({"article_id":"excluded","volume":"1",
                     "bounded_comparison":{"status":"bounded_differences_detected"}})
        a=sample_exact(rows)
        self.assertEqual(len(a),25)
        self.assertEqual(a,sample_exact(list(reversed(rows))))
        for v in range(1,6):
            self.assertEqual(sum(r["volume"]==str(v) for r in a),5)
        self.assertNotIn("excluded",[r["article_id"] for r in a])

    def test_retained_volume_requires_matching_input_and_seal(self):
        article={"article_id":"a","volume":"1"}
        control={"article_id":"a","status":"neither_pattern"}
        report=seal_volume({"volume":"1","input_sha256":"pin","articles":[article],
                            "literal_control_rows":[control]})
        meta={k:v for k,v in report.items() if k not in ("articles","literal_control_rows")}
        retained={"schema":3,"publication_permitted":False,"volumes":{"1":meta},
                  "articles":[article,{"article_id":"b","volume":"2"}],
                  "literal_control_rows":[control]}
        self.assertEqual(retained_volume(retained,"1","pin"),report)
        self.assertIsNone(retained_volume(retained,"1","other"))
        self.assertIsNone(retained_volume({**retained,"schema":2},"1","pin"))
        article["changed"]=True
        with self.assertRaises(ValueError):
            retained_volume(retained,"1","pin")

    def test_review_batches_preserve_inventory_and_budget(self):
        rows=[{"article_id":str(i),"volume":"1","research_pages":[i],
               "source_latin_words":n,"reasons":["text_difference"],
               "documentary_status":"unread"} for i,n in enumerate([8,8,25,0,1])]
        rows.append({**rows[0],"article_id":"approved","documentary_status":"independently_validated"})
        batches=review_batches(rows,10)
        self.assertEqual([i for b in batches for i in b["article_ids"]],["0","1","2","3","4"])
        self.assertEqual(sum(b["source_latin_words"] for b in batches),42)
        self.assertEqual(sum(b["oversized_single_article"] for b in batches),1)
        self.assertTrue(all(b["budget_units"]<=10 or len(b["article_ids"])==1 for b in batches))

    def test_literal_screen_catches_lost_diacritic_and_hyphen(self):
        # The historical Latin tokenizer drops non-ASCII stress signs.
        # Isolate a lost diacritic with identical ASCII separators.
        r=bounded_difference("a-dar'-sa. See ADASA.","a-där'-sa. See ADASA.")
        self.assertEqual(r["status"],"bounded_latin_exact_candidate")
        self.assertEqual(r["orthographic_screen"]["literal_equivalence_status"],
                         "literal_difference_despite_latin_match")
        self.assertTrue(r["orthographic_screen"]["literal_difference_spans"])

    def test_script_sequences_detect_equal_count_substitution(self):
        r=bounded_difference("one two three four λόγος","one two three four νόμος")
        self.assertFalse(r["script_count_difference"])
        self.assertEqual(r["orthographic_screen"]["script_sequence_differences"],["GREEK"])

    def test_stress_glyph_only_and_opening_diagnostic(self):
        self.assertEqual(orthographic_screen("dū'al-iz'm","dū′al-iz′m",True)
                         ["literal_equivalence_status"],"stress_sign_glyph_only")
        self.assertTrue(opening_stress_hyphen("sho'-bred. See SHEWBREAD."))
        self.assertFalse(opening_stress_hyphen("shō′bred. See SHEWBREAD."))
        self.assertFalse(opening_stress_hyphen("The article. Later foo'-bar."))

    def test_reference_inventory_does_not_guess_destination(self):
        import xml.etree.ElementTree as ET
        xml=ET.fromstring("""<TEI xmlns="http://www.tei-c.org/ns/1.0"><text><body>
        <div xml:id="a" n="A"><p><ref target="#b" xml:id="r1">B</ref>
        <ref target="#b" xml:id="r2">C</ref><seg type="unlinked-source-reference"
        n="ISBE:B" xml:id="r3">B</seg></p></div>
        <div xml:id="b" n="B"><p/></div></body></text></TEI>""")
        r=reference_inventory(xml,{"a"})
        self.assertEqual(r["counts"],{"label_matches_destination_key":1,
            "label_or_alias_requires_review":1,"unlinked_unique_visible_key_candidate":1})
        self.assertEqual(len(r["sample_reference_inventory"]),3)
        self.assertFalse(r["publication_permitted"])
