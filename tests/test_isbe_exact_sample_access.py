import unittest
import pymupdf
from scripts.isbe_exact_sample_access import context_boxes

class SampleAccessTests(unittest.TestCase):
    def test_same_column_and_transition(self):
        with pymupdf.open() as doc:
            doc.new_page(width=400,height=600)
            doc.new_page(width=400,height=600)
            a={"page":1,"column":"left","y":100}
            b={"page":1,"column":"left","y":115}
            boxes=context_boxes(a,b,"1",doc)
            self.assertEqual(len(boxes),1)
            self.assertEqual(boxes[0][2],300)
            self.assertLess(boxes[0][1][1],100/600)
            self.assertGreater(boxes[0][1][3],115/600)
            self.assertEqual(context_boxes(a,{**b,"column":"right"},"1",doc),
                             [(1,[0,0,1,1],200)])
            self.assertEqual(len(context_boxes(a,{**b,"page":2},"1",doc)),2)
            with self.assertRaises(ValueError):
                context_boxes(a,{**b,"page":3},"1",doc)
