import copy
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

from scripts.integrate_isbe_candidate import (
    ARCHIVE, archived_files, assemble_complete, prepare_complete_delta,
    stale_article_corrections, verify_complete_repository,
)
from scripts.prepare_isbe_independent_units import LEDGER, reconcile
from scripts.validate_translation_identity import TEI,entries
from tests.test_prepare_isbe_independent_units import IndependentUnitTests


class IntegratedCandidateTests(IndependentUnitTests):
    def context(self):
        return {"xml":self.root,"articles":self.articles,"states":{},
                "nav":self.nav,"observations":self.observations,
                "independent_events":[],"independent_archive":{},
                "independent":reconcile(self.nav,self.observations,[],self.articles),
                "stale_article_corrections":[]}

    def test_combined_candidate_and_versioned_archive(self):
        context=self.context()
        preface=self.event_for(self.non,"retain_non_article")
        delta,xml=prepare_complete_delta(context,[],[self.event,preface])
        self.assertIn(LEDGER,delta)
        self.assertEqual(len([p for p in delta if p.startswith(ARCHIVE+"/")]),4)
        self.assertEqual([k for _,k in entries(xml.find("./"+TEI+"text/"+TEI+"body"))],
                         ["A","AA","B"])
        self.assertFalse(any(p.startswith("editions/fr/") for p in delta))
        self.assertEqual(context["independent_events"],[])

    def test_historical_sidecars_survive_superseding_observation(self):
        before=archived_files(self.nav,self.observations,[self.event],self.articles)
        updated=copy.deepcopy(self.obs)
        updated.update(observation_id="two",supersedes="one")
        self.observations.append(updated)
        after=archived_files(self.nav,self.observations,[self.event],self.articles)
        self.assertEqual(before,after)
        context=self.context()
        context["independent"]=reconcile(self.nav,self.observations,[self.event],self.articles)
        with self.assertRaises(ValueError):
            assemble_complete(context)

    def test_stale_article_evidence_blocks_full_candidate(self):
        event={"receipt":{"correction_id":"c1"},
               "proposal":{"evidence":[{"observation_id":"obsolete"}]}}
        self.assertEqual(stale_article_corrections([event],self.observations),["c1"])
        context=self.context()
        context["stale_article_corrections"]=["c1"]
        with self.assertRaises(ValueError):
            assemble_complete(context)

    @unittest.skipUnless(Path("witnesses/print/page-supplement/RECEIPT.json").is_file()
                         and Path(LEDGER).is_file(),"Research corpus only")
    def test_actual_repository_integration(self):
        context=verify_complete_repository(Path("."))
        xml=assemble_complete(context)
        self.assertEqual(len(entries(xml.find("./"+TEI+"text/"+TEI+"body"))),9380+
            sum(s["disposition"]=="restore_article" for s in context["independent"]["states"].values()))
        self.assertEqual(context["summary"]["french_drafts"],5436)


if __name__=="__main__":
    unittest.main()
