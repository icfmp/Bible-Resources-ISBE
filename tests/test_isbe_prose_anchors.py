import unittest
from scripts.isbe_prose_anchors import anchor_candidates, propose

class ProseAnchorTests(unittest.TestCase):
    def entry(self, ident, tokens):
        return {"article_xml_id":ident,"key":ident,"source_latin_tokens":tokens}
    def test_exact_article_rescue(self):
        tokens=["word"+str(i) for i in range(90)]
        e=self.entry("a",tokens)
        lines=[{"page":10,"text":" ".join(tokens[:45])},
               {"page":11,"text":" ".join(tokens[45:])}]
        h=anchor_candidates([e],lines)
        r=propose(e,h["a"],{"status":"unlocated","extract":None},20,"1")
        self.assertEqual(r["status"],"provisional_prose_interval")
        self.assertEqual(r["candidate"],{"first_page":9,"last_page":12})
        self.assertFalse(r["documentary_clean_verified"])
    def test_duplicate_ocr_rejected(self):
        tokens=["word"+str(i) for i in range(90)]
        e=self.entry("a",tokens)
        h=anchor_candidates([e],[{"page":10,"text":" ".join(tokens)},
                                  {"page":20,"text":" ".join(tokens)}])
        self.assertNotIn("a",h)
    def test_short_and_gap(self):
        e=self.entry("a",["a"]*6)
        self.assertEqual(propose(e,[],{"status":"unlocated"},100,"5")["status"],
                         "short_article_requires_other_evidence")
        tokens=["word"+str(i) for i in range(90)]
        e=self.entry("a",tokens)
        h=anchor_candidates([e],[{"page":78,"text":" ".join(tokens)}])
        self.assertEqual(propose(e,h["a"],{"status":"unlocated"},100,"5")["status"],
                         "scan_gap_or_order_conflict")
    def test_old_heading_conflict(self):
        tokens=["word"+str(i) for i in range(90)]
        e=self.entry("a",tokens)
        h=anchor_candidates([e],[{"page":10,"text":" ".join(tokens)}])
        self.assertEqual(propose(e,h["a"],{"status":"heading_only","extract":{"first_page":20}},30,"1")["status"],
                         "heading_conflict")
