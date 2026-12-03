import copy
import tempfile
import unittest
from pathlib import Path

import pymupdf

from scripts.extract_isbe_research_asset import prepare_asset
from scripts.stage_isbe_correction_revisions import observation_digest
from scripts.validate_translation_identity import sha256
from tests.test_validate_isbe_documentary_pages import navigation,observation,region


class ResearchAssetTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        pdf=self.root/"witnesses/print/original/volume-1.pdf"
        pdf.parent.mkdir(parents=True)
        with pymupdf.open() as doc:
            for _ in range(3):
                page=doc.new_page(width=200,height=100)
                page.draw_rect(pymupdf.Rect(20,20,80,80),fill=(0,0,0))
            doc.save(pdf)
        self.nav=navigation()
        self.nav["volumes"]["1"]["original_sha256"]=sha256(pdf)
        self.obs=observation(self.nav,1,"fixture",region())
        self.request={"asset_id":"fixture-image","kind":"illustration",
                      "observation_id":"fixture","observation_sha256":observation_digest(self.obs),
                      "region_index":0,"unit_id":"id-a","bbox":[0.1,0.2,0.4,0.8],
                      "caption_status":"uncertain","notes":"Synthetic test only"}

    def tearDown(self):
        self.temp.cleanup()

    def test_exact_repeatable_crop_and_provenance(self):
        raw,receipt=prepare_asset(self.root,self.nav,[self.obs],self.request,72)
        again,other=prepare_asset(self.root,self.nav,[self.obs],self.request,72)
        self.assertEqual(raw,again)
        self.assertEqual(receipt,other)
        self.assertEqual((receipt["render"]["width"],receipt["render"]["height"]),(60,60))
        self.assertEqual(receipt["original_sha256"],self.obs["original_sha256"])
        self.assertFalse(receipt["publication_permitted"])
        self.assertFalse(receipt["enhancement_applied"])

    def test_reject_outside_region_stale_observation_wrong_unit_and_drift(self):
        for case in ("box","digest","unit","kind","stale","pdf"):
            p=copy.deepcopy(self.request)
            observations=[self.obs]
            if case=="box": p["bbox"]=[0,0,1,1]
            elif case=="digest": p["observation_sha256"]="wrong"
            elif case=="unit": p["unit_id"]="id-b"
            elif case=="kind": p["kind"]="other"
            elif case=="stale":
                newer=copy.deepcopy(self.obs)
                newer.update(observation_id="newer",supersedes="fixture")
                observations.append(newer)
            else:
                (self.root/"witnesses/print/original/volume-1.pdf").write_bytes(b"changed")
            with self.subTest(case=case),self.assertRaises(ValueError):
                prepare_asset(self.root,self.nav,observations,p,72)


if __name__=="__main__":
    unittest.main()
