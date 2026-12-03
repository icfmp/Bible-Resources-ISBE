import unittest
from scripts.consolidate_isbe_locators import select,crosses_gap,page_refs
from scripts.isbe_pdf_witness import GAP

class ConsolidatedLocatorTests(unittest.TestCase):
    def test_priority_and_guard(self):
        old={"extract":{"whole_article_candidate":False}}
        prose={"candidate":{"extract_sha256":"a"}}
        self.assertEqual(select(old,prose,{},{}),("prose_anchor",prose["candidate"]))
        old["extract"]["whole_article_candidate"]=True
        self.assertEqual(select(old,prose,{},{}),("heading_index",old["extract"]))
    def test_no_guess(self):
        self.assertEqual(select({"extract":{"whole_article_candidate":False}}, {}, {}, {}),(None,None))
        self.assertTrue(crosses_gap("5",[78,79],GAP))
        self.assertFalse(crosses_gap("5",[79,80],GAP))
        self.assertFalse(crosses_gap("4",[78,79],GAP))
    def test_pages(self):
        nav={"volumes":{"1":{"pages":{"1":{"locator":{"file":"a.pdf","local_page":1}},
                                     "2":{"locator":{"file":"b.pdf","local_page":1}}}}}}
        self.assertEqual([x["file"] for x in page_refs(nav,"1",[1,2])],["a.pdf","b.pdf"])
        self.assertEqual(page_refs(nav,"1",None),[])
        with self.assertRaises(ValueError):
            page_refs(nav,"1",[1,3])
