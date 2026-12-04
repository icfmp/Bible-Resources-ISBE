import unittest
from scripts.prepare_isbe_literal_review_batch import group_edits,replace_once

class LiteralReviewTests(unittest.TestCase):
    def test_exact(self):
        self.assertEqual(replace_once("a b","a","A"),"A b")
        with self.assertRaises(ValueError):
            replace_once("a a","a","A")
    def test_group_two_changes_same_slot_and_french_noop(self):
        row={"blocks":[[1,"",[[2,"text","a old"]]]]}
        old={(2,"text"):{"target":"a correct"}}
        item={"page_label":"1","image_sha256":"x","packet_run":1,"packet_job":2}
        en,fr,evidence=group_edits(row,old,[{"before":"a","after":"A","french_before":"a","french_after":"A"},{"before":"old","after":"new","french_before":"correct","french_after":"correct"}],{},item)
        self.assertEqual(en[0]["after"],"A new")
        self.assertEqual(fr[0]["after"],"A correct")
        self.assertEqual(len(evidence),2)
    def test_missing_french_fails(self):
        row={"blocks":[[1,"",[[2,"text","a"]]]]}
        with self.assertRaises(ValueError):
            group_edits(row,{},[{"before":"a","after":"b","french_before":"a","french_after":"b"}],{}, {})
