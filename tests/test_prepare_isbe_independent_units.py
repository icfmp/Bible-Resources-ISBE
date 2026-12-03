import copy
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

from scripts.export_tei_markdown_corpus import original_nodes
from scripts.index_isbe_page_navigation import build_index
from scripts.prepare_isbe_independent_units import (
    LEDGER, active_regions, assemble_dictionary, candidate_files, decode, encode,
    evidence_refs, reconcile, restored_id,
)
from scripts.validate_translation_identity import TEI,XML_ID,read_body,entries
from tests.test_export_tei_markdown_corpus import specimen
from tests.test_index_isbe_page_navigation import fixture
from tests.test_validate_isbe_documentary_pages import observation,region


class IndependentUnitTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        path=Path(self.temp.name)/"source.xml"
        specimen(path)
        self.root,body=read_body(path)
        self.articles={a.get(XML_ID):a for a in body}
        index,receipt=fixture()
        self.nav=build_index(index,receipt)
        self.unit="printed_only:missing-example"
        self.non="non_article:preface-example"
        self.obs=observation(self.nav,1,"one",region("printed_only",self.unit))
        self.obs["regions"].append(region("non_article",self.non))
        self.observations=[self.obs]
        self.report,self.regions=active_regions(self.nav,self.observations)
        self.event=self.event_for(self.unit,"restore_article")

    def tearDown(self):
        self.temp.cleanup()

    def event_for(self,unit,kind):
        ident=restored_id(unit) if kind=="restore_article" else None
        attrs={"type":"entry","n":"AA",XML_ID:ident} if ident else {"type":"non-article","n":"Preface"}
        node=ET.Element(TEI+"div",attrs)
        ET.SubElement(node,TEI+"head",{"type":"index"} if ident else {}).text="AA" if ident else "Preface"
        ET.SubElement(node,TEI+"p").text="Synthetic witness text."
        return {"event_id":unit+":1","unit_id":unit,"supersedes":None,
                "disposition":kind,"rationale":"Synthetic fixture",
                "comparison_notes":"Synthetic comparison","evidence":evidence_refs(self.regions[unit]),
                "article_id":ident,"source_map":original_nodes(node),
                "insertion":{"previous":"isbe-test-a","next":"isbe-test-b"} if ident else None}

    def run_reconciliation(self,events):
        return reconcile(self.nav,self.observations,events,self.articles)

    def test_restore_article_without_french_and_keep_preface_separate(self):
        preface=self.event_for(self.non,"retain_non_article")
        state=self.run_reconciliation(decode(encode([self.event,preface])))
        self.assertEqual(state["pending_units"],[])
        self.assertIsNone(state["states"][self.unit]["french_markdown"])
        self.assertEqual(len(candidate_files(state)),4)
        xml=assemble_dictionary(self.root,state)
        body=xml.find("./"+TEI+"text/"+TEI+"body")
        self.assertEqual([key for _,key in entries(body)],["A","AA","B"])
        self.assertNotIn("Preface",ET.tostring(xml).decode())
        self.assertEqual(len(list(self.root.find("./"+TEI+"text/"+TEI+"body"))),2)
        self.assertFalse(state["publication_permitted"])

    def test_unknown_unresolved_and_stale_are_not_restorations(self):
        self.assertEqual(len(self.run_reconciliation([])["pending_units"]),2)
        newer=copy.deepcopy(self.obs)
        newer.update(observation_id="two",supersedes="one")
        self.observations.append(newer)
        state=self.run_reconciliation([self.event])
        self.assertEqual(state["stale_units"],[self.unit])
        with self.assertRaises(ValueError):
            assemble_dictionary(self.root,state)
        updated=copy.deepcopy(self.event)
        updated.update(event_id="new-event",supersedes=self.event["event_id"],
                       evidence=evidence_refs(active_regions(self.nav,self.observations)[1][self.unit]))
        self.assertEqual(self.run_reconciliation([self.event,updated])["stale_units"],[])

    def test_partial_boundary_and_wrong_kind_rejected(self):
        self.obs["review_extent"]="partial"
        self.event["evidence"]=evidence_refs(active_regions(self.nav,self.observations)[1][self.unit])
        with self.assertRaises(ValueError):
            self.run_reconciliation([self.event])
        self.obs["review_extent"]="whole_page"
        with self.assertRaises(ValueError):
            self.run_reconciliation([self.event_for(self.non,"restore_article")])

    def test_duplicate_key_bad_insertion_and_duplicate_ids_rejected(self):
        for case in ("key","gap","id"):
            p=copy.deepcopy(self.event)
            if case=="key": p["source_map"][0]["attributes"]["n"]="a"
            elif case=="gap": p["insertion"]["next"]=None
            else: p["source_map"][1]["attributes"][XML_ID]="test-head"
            with self.subTest(case=case),self.assertRaises(ValueError):
                assemble_dictionary(self.root,self.run_reconciliation([p]))

    def test_multiple_restorations_require_explicit_order(self):
        first=copy.deepcopy(self.event)
        second_unit="printed_only:another-example"
        self.obs["regions"].append(region("printed_only",second_unit))
        self.report,self.regions=active_regions(self.nav,self.observations)
        first["evidence"]=evidence_refs(self.regions[self.unit])
        second=self.event_for(second_unit,"restore_article")
        second["source_map"][0]["attributes"]["n"]="AB"
        second["source_map"][1]["text"]="AB"
        with self.assertRaisesRegex(ValueError,"explicit positions"):
            assemble_dictionary(self.root,self.run_reconciliation([first,second]))
        first["insertion"]["position"]=2
        second["insertion"]["position"]=1
        xml=assemble_dictionary(self.root,self.run_reconciliation([first,second]))
        self.assertEqual([k for _,k in entries(xml.find("./"+TEI+"text/"+TEI+"body"))],
                         ["A","AB","AA","B"])
        second["insertion"]["position"]=2
        with self.assertRaisesRegex(ValueError,"explicit positions"):
            assemble_dictionary(self.root,self.run_reconciliation([first,second]))

    def test_existing_article_reconciliation_does_not_create_entry(self):
        p=copy.deepcopy(self.event)
        p.update(disposition="existing_article",article_id="isbe-test-a",source_map=None,insertion=None)
        result=self.run_reconciliation([p])
        self.assertEqual(candidate_files(result),{})
        self.assertEqual(ET.tostring(assemble_dictionary(self.root,result)),ET.tostring(self.root))

    @unittest.skipUnless(Path(LEDGER).is_file(),"Independent ledger not present")
    def test_initial_ledger_parses(self):
        events=decode(Path(LEDGER).read_text(encoding="utf-8"))
        self.assertIsInstance(events,list)


if __name__=="__main__":
    unittest.main()
