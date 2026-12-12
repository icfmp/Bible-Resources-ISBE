import unittest
from scripts.prepare_isbe_literal_review_batch import bind_regions,group_edits,packet_provenance,replace_once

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
    def test_local_renderer_and_remote_job_are_alternative_evidence(self):
        local = {"packet_renderer": "PyMuPDF 1.26.5"}
        self.assertEqual(packet_provenance(local), local)
        for invalid in ({}, {"packet_run": 42}, {**local, "packet_run": 42, "packet_job": 43}):
            with self.assertRaises(ValueError):
                packet_provenance(invalid)

    def test_missing_french_fails(self):
        row={"blocks":[[1,"",[[2,"text","a"]]]]}
        with self.assertRaises(ValueError):
            group_edits(row,{},[{"before":"a","after":"b","french_before":"a","french_after":"b"}],{}, {})

    def test_multi_region_pins_and_edit_binding(self):
        pins=[{"observation_id":"p","region_index":7,"page_label":"4","image_sha256":"a"},
              {"observation_id":"p","region_index":8,"page_label":"4","image_sha256":"b"}]
        refs=[{"observation_id":"p","region_index":7},{"observation_id":"p","region_index":8}]
        receipt={"spec":{"regions":[{**r,"printed_folio":{"label":"4"}} for r in refs]},
                 "fragments":[{"render":{"png_sha256":p["image_sha256"]}} for p in pins]}
        item={"regions":pins,"packet_run":1,"packet_job":2}
        bindings=bind_regions(receipt,refs,item)
        row={"blocks":[[1,"",[[2,"text","a old"]]]]}
        old={(2,"text"):{"target":"a correct"}}
        edits=[{"before":"a","after":"A","french_before":"a","french_after":"A","evidence_region":0},
               {"before":"old","after":"new","french_before":"correct","french_after":"correct","evidence_region":1}]
        en,fr,evidence=group_edits(row,old,edits,{},item,bindings)
        self.assertEqual(en[0]["after"],"A new")
        self.assertEqual(fr[0]["after"],"A correct")
        self.assertEqual([(e["region_index"],e["image_sha256"]) for e in evidence],[(7,"a"),(8,"b")])
        for bad in (None,-1,2,True):
            with self.assertRaises(ValueError):
                group_edits(row,old,[{**edits[0],"evidence_region":bad}],{},item,bindings)
        with self.assertRaises(ValueError):
            group_edits(row,old,[{k:v for k,v in edits[0].items() if k!="evidence_region"}],{},item,bindings)
        with self.assertRaisesRegex(ValueError, "fragment that was reviewed"):
            group_edits(row,old,edits,{},dict(item, reviewed_fragments=[0]),bindings)
        for indices in ([], [0, 0], [1, 0], [True], [2]):
            with self.assertRaisesRegex(ValueError, "ordered packet indices"):
                group_edits(row,old,edits,{},dict(item, reviewed_fragments=indices),bindings)
        for bad_pins in (pins[:1],pins[::-1],[pins[0],{**pins[1],"image_sha256":"wrong"}],[pins[0],pins[0]]):
            with self.assertRaises(ValueError):
                bind_regions(receipt,refs,{**item,"regions":bad_pins})

    def test_legacy_single_region_pin(self):
        pin={"observation_id":"p","region_index":1,"page_label":"3","image_sha256":"a"}
        ref={"observation_id":"p","region_index":1}
        receipt={"spec":{"regions":[{**ref,"printed_folio":{"label":"3"}}]},
                 "fragments":[{"render":{"png_sha256":"a"}}]}
        self.assertEqual(bind_regions(receipt,[ref],pin),[(ref,pin)])
