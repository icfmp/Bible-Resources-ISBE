import copy
import tempfile
import unittest
from pathlib import Path

import pymupdf

from scripts.extract_isbe_visual_packets import materialize_packets,plan_packets
from scripts.validate_translation_identity import sha256
from tests.test_validate_isbe_documentary_pages import navigation,observation,region


class VisualPacketTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.base=Path(self.temp.name)
        self.root=self.base/"repo"
        self.cache=self.base/"cache"
        self.pdf=self.root/"witnesses/print/original/volume-1.pdf"
        self.pdf.parent.mkdir(parents=True)
        with pymupdf.open() as doc:
            for i in range(3):
                page=doc.new_page(width=200,height=100)
                page.insert_text((25,35),f"Left {i}")
                page.insert_text((120,35),f"Right {i}")
            doc.save(self.pdf)
        self.nav=navigation()
        self.nav["volumes"]["1"]["original_sha256"]=sha256(self.pdf)
        a=region("article","id-a",True,False)
        a["bbox"]=[0.1,0.2,0.5,0.8]
        b=region("article","id-a",False,True)
        b["bbox"]=[0.5,0.2,0.9,0.8]
        self.first=observation(self.nav,1,"first",a)
        self.second=observation(self.nav,2,"second",b)
        self.obs=[self.first,self.second]

    def tearDown(self):
        self.temp.cleanup()

    def materialize(self,obs=None):
        return materialize_packets(self.root,self.nav,self.obs if obs is None else obs,
                                   ["id-a"],self.cache,72)[0]

    def test_order_cache_and_pixel_reduction(self):
        p=self.materialize()
        self.assertFalse(p["cache_hit"])
        self.assertEqual(len(p["images"]),2)
        self.assertEqual(p["cropped_pixels"],9600)
        self.assertEqual(p["full_page_pixels_estimate"],40000)
        again=self.materialize()
        self.assertTrue(again["cache_hit"])
        self.assertEqual(p["images"],again["images"])
        plan=plan_packets(self.nav,self.obs,["id-a"],72)[0]
        self.assertEqual([x["physical_page"] for x in plan["regions"]],[1,2])

    def test_context_padding_preserves_observation_and_changes_cache_key(self):
        exact=self.materialize()
        plan=plan_packets(self.nav,self.obs,["id-a"],72,(0.2,0.3))[0]
        self.assertEqual(plan["regions"][0]["bbox"],[0.1,0.2,0.5,0.8])
        self.assertEqual(plan["regions"][0]["render_bbox"],[0,0,0.7,1])
        self.assertEqual(plan["regions"][1]["render_bbox"],[0.3,0,1,1])
        base=plan_packets(self.nav,self.obs,["id-a"],72)[0]
        self.assertEqual(plan["regions"][0]["observation_sha256"],
                         base["regions"][0]["observation_sha256"])
        padded=materialize_packets(self.root,self.nav,self.obs,["id-a"],
                                   self.cache,72,(0.2,0.3))[0]
        self.assertNotEqual(exact["receipt"],padded["receipt"])
        self.assertGreater(padded["cropped_pixels"],exact["cropped_pixels"])
        self.assertTrue(materialize_packets(self.root,self.nav,self.obs,["id-a"],
                        self.cache,72,(0.2,0.3))[0]["cache_hit"])
        with self.assertRaises(ValueError):
            plan_packets(self.nav,self.obs,["id-a"],72,(-0.1,0.1))

    def test_incomplete_or_known_gap_never_materializes(self):
        with self.assertRaises(ValueError):
            self.materialize([self.first])
        self.nav["known_missing_printed_folios"]={"volume":"1","before_pdf_page":1,"after_pdf_page":2}
        with self.assertRaises(ValueError):
            self.materialize()

    def test_observation_revision_changes_key_and_bad_cache_rejected(self):
        prior=self.materialize()
        new=copy.deepcopy(self.second)
        new.update(observation_id="new",supersedes="second")
        new["regions"][0]["bbox"]=[0.5,0.2,0.95,0.8]
        current=self.materialize(self.obs+[new])
        self.assertFalse(current["cache_hit"])
        self.assertNotEqual(prior["receipt"],current["receipt"])
        Path(current["images"][0]).write_bytes(b"tampered")
        with self.assertRaises(ValueError):
            self.materialize(self.obs+[new])

    def test_original_drift_even_on_cache_hit(self):
        self.materialize()
        self.pdf.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.materialize()


if __name__=="__main__":
    unittest.main()
