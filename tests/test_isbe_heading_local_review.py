import unittest
from scripts.isbe_heading_local_review import align,evaluate,context_range,position_map,verify_navigation

class LocalReviewTests(unittest.TestCase):
    def test_exact_short(self):
        method,e=align("see the prophet joel".split(),"see the prophet joel next entry".split())
        self.assertEqual(method,"ordered_exact_short_body")
        self.assertEqual(e["last_token"],3)
    def test_duplicate_short(self):
        self.assertEqual(align("see the prophet".split(),"see the prophet see the prophet".split())[0],
                         "ambiguous_short_body")
    def test_full_body_with_ocr_noise(self):
        source=["word"+str(i) for i in range(100)]
        body=source.copy()
        body[22]="noise"
        body[70]="typo"
        method,e=align(source,["preface"]+body+["next","entry"])
        self.assertEqual(method,"ordered_local_body_alignment")
        self.assertEqual(e["last_token"],100)
    def test_middle_only_rejected(self):
        source=["word"+str(i) for i in range(100)]
        self.assertIsNone(align(source,source[15:80])[1])
    def test_no_crossing_trusted_heading(self):
        e={"key":"ABBA","source_latin_tokens":["see","the","father"]}
        lines=[{"page":10,"text":"ABBA"},{"page":10,"text":"ABBE: see the father"}]
        self.assertIsNone(evaluate(e,lines,0,[0,1],30,"1",{})[1])
    def test_known_gap(self):
        self.assertEqual(context_range("5",78,100),(77,78))
        self.assertEqual(context_range("5",79,100),(79,80))
        self.assertIsNone(evaluate({},[],None,[],100,"5",{"known_scan_gap_near_extract":True})[1])
    def test_ambiguous_coordinate(self):
        x={"page":1,"column":"left","y":20}
        self.assertIsNone(position_map([x,x])[(1,"left",20)])

    def test_retained_json_observation_tuples(self):
        nav={"observed_non_article_units":{"unit":{"pages":[("1",4)]}}}
        retained={"observed_non_article_units":{"unit":{"pages":[["1",4]]}}}
        verify_navigation(nav,retained)
        retained["observed_non_article_units"]["unit"]["pages"][0][1]=5
        with self.assertRaises(ValueError):
            verify_navigation(nav,retained)
