import unittest
from scripts.isbe_structural_anchors import heading_positions, locate

def entry(key, body):
    return {"article_xml_id":key,"key":key,"source_latin_tokens":body.split()}

def line(text,page=10,y=1):
    return {"text":text,"page":page,"column":"left","y":y}

class StructuralAnchorTests(unittest.TestCase):
    def test_short_redirect(self):
        e=entry("ABBA","see father")
        lines=[line("ABBA: See FATHER."),line("ABBE: a different entry")]
        hits,heads=heading_positions([e,entry("ABBE","a different entry")],lines)
        s,c=locate(e,lines,hits["ABBA"],heads,50,"1",{})
        self.assertEqual(s,"provisional_structural_interval")
        self.assertEqual(c["method"],"exact_short_body_after_heading")
    def test_two_candidates_ambiguous(self):
        e=entry("ABBA","see father")
        lines=[line("ABBA: See FATHER."),line("ABBA: See FATHER.",20)]
        hits,heads=heading_positions([e],lines)
        self.assertEqual(locate(e,lines,hits["ABBA"],heads,50,"1",{})[0],"ambiguous")
    def test_no_crossing_next_head(self):
        e=entry("ABBA","see father")
        lines=[line("ABBA"),line("ABBE: See FATHER.")]
        hits,heads=heading_positions([e,entry("ABBE","see father")],lines)
        self.assertEqual(locate(e,lines,hits["ABBA"],heads,50,"1",{})[0],"unresolved")
    def test_long_physical_order(self):
        body=" ".join("word"+str(i) for i in range(100))
        e=entry("ZETA",body)
        lines=[line("ZETA: "+body[:0]),line(body),line("ALPHA",11)]
        hits,heads=heading_positions([entry("ALPHA",""),e],lines)
        self.assertEqual(locate(e,lines,hits["ZETA"],heads,50,"1",{})[0],
                         "provisional_structural_interval")
    def test_scan_gap(self):
        e=entry("ABBA","see father")
        lines=[line("ABBA: See FATHER.",78)]
        hits,heads=heading_positions([e],lines)
        self.assertEqual(locate(e,lines,hits["ABBA"],heads,100,"5",{})[0],"unresolved")
