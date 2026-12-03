import unittest
from scripts.isbe_residual_anchors import candidates,evaluate,near

def e(key,body):
    return {"key":key,"article_xml_id":key,"source_latin_tokens":body.split()}
def l(text,page=10):
    return {"text":text,"page":page,"column":"left","y":20}

class ResidualAnchorTests(unittest.TestCase):
    def test_ocr_typo_with_exact_body(self):
        item=e("ABADIAS","see the prophet obadiah")
        lines=[l("ABAD1AS: see the prophet obadiah")]
        status,c=evaluate(item,lines,candidates([item],lines)["ABADIAS"],[],20,"1",{})
        self.assertEqual(status,"provisional_residual_interval")
        self.assertFalse(c["exact_title"])
    def test_typo_without_body(self):
        item=e("ABADIAS","see the prophet obadiah")
        lines=[l("ABAD1AS: different passage")]
        self.assertEqual(evaluate(item,lines,candidates([item],lines)["ABADIAS"],[],20,"1",{})[0],"unresolved")
    def test_ambiguous(self):
        item=e("ABADIAS","see the prophet obadiah")
        lines=[l("ABAD1AS: see the prophet obadiah"),l("ABAD1AS: see the prophet obadiah",15)]
        self.assertEqual(evaluate(item,lines,candidates([item],lines)["ABADIAS"],[1],20,"1",{})[0],"ambiguous")
    def test_short_title_no_fuzzy(self):
        self.assertFalse(near("AAR","ABR"))
    def test_gap(self):
        item=e("ABADIAS","see the prophet obadiah")
        lines=[l("ABAD1AS: see the prophet obadiah",78)]
        self.assertEqual(evaluate(item,lines,candidates([item],lines)["ABADIAS"],[],100,"5",{})[0],"unresolved")
