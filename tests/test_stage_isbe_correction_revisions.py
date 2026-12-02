import copy
import tempfile
import unittest
from pathlib import Path

from scripts.isbe_translation_jsonl import render, slots
from scripts.migrate_isbe_manuscripts import english_markdown, record
from scripts.prepare_isbe_clean_correction import digest
from scripts.stage_isbe_correction_revisions import (
    LEDGER, encode_ledger, observation_digest, paths, prepare_delta, parse_ledger,
)
from scripts.validate_translation_identity import read_body
from tests.test_export_tei_markdown_corpus import specimen
from tests.test_index_isbe_page_navigation import fixture
from scripts.index_isbe_page_navigation import build_index
from tests.test_prepare_isbe_clean_correction import proposal
from tests.test_validate_isbe_documentary_pages import observation, region


class RevisionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        path = Path(self.temp.name) / "source.xml"
        specimen(path)
        _, body = read_body(path)
        self.article = body[0]
        row = record(self.article)
        self.ident = row["article_id"]
        self.clean = english_markdown(self.article, row)
        self.fr = render(row, ["French " + s[2] for s in slots(row)])
        self.en_path, self.fr_path, self.map_path = paths(self.ident)
        self.files = {self.en_path:self.clean,self.fr_path:self.fr,LEDGER:encode_ledger([])}
        self.articles = {self.ident:self.article}
        self.inventory = {self.ident:{"article_id":self.ident,"source_key":row["source_key"],
                        "source_markdown_sha256":digest(self.clean),"target_markdown_sha256":digest(self.fr),
                        "migration_review_flags":[{"reason":"retain this"}],
                        "first_draft":"migrated"}}
        index, receipt = fixture()
        index["articles"][0]["article_id"] = self.ident
        self.nav = build_index(index, receipt)
        self.obs = observation(self.nav,1,"evidence-1",region("article",self.ident))
        self.observations = [self.obs]
        n,p,old = next(s for s in slots(row) if s[2]=="In the ")
        self.plan = proposal(self.article,self.clean,self.fr,(n,p),"In a ","French In a ")
        self.plan["previous_correction_id"] = None
        self.plan["evidence"] = [{"observation_id":"evidence-1","observation_sha256":observation_digest(self.obs),
                                  "witness_sha256":self.obs["original_sha256"],"page_label":"1",
                                  "reading":"In a ","region_index":0,"node":n,"part":p}]

    def tearDown(self):
        self.temp.cleanup()

    def stage(self, plans):
        return prepare_delta(self.articles,self.inventory,self.files[LEDGER],
                             self.nav,self.observations,plans,self.files.get)

    def test_complete_delta_and_replay(self):
        delta = self.stage([self.plan])
        self.assertEqual(set(delta),{LEDGER,self.en_path,self.fr_path,self.map_path})
        self.assertEqual(self.files[self.en_path],self.clean)
        event = parse_ledger(delta[LEDGER])[0]
        self.assertEqual(event["progress"]["migration_review_flags"],[{"reason":"retain this"}])
        self.assertFalse(event["receipt"]["editorial_approval"])
        self.assertFalse(event["receipt"]["documentary_evidence_verified"])
        self.assertTrue(event["receipt"]["documentary_locator_binding_verified"])
        self.files.update(delta)
        second = copy.deepcopy(self.plan)
        receipt = event["receipt"]
        second.update(correction_id="second",previous_correction_id=receipt["correction_id"],
                      source_article_sha256_before=receipt["source_article_sha256_after"],
                      source_markdown_sha256_before=receipt["source_markdown_sha256_after"],
                      french_markdown_sha256_before=receipt["french_markdown_sha256_after"])
        second["changes"][0].update(before="In a ",after="In a different ")
        second["french_sync"][0].update(before="French In a ",after="French In a different ")
        second["evidence"][0]["reading"]="In a different "
        more = self.stage([second])
        self.assertEqual(len(parse_ledger(more[LEDGER])),2)
        self.assertIn("French In a different ",more[self.fr_path])

    def test_reject_bad_evidence_and_untracked_draft(self):
        for case in ("observation","digest","region","reading","folio","superseded"):
            plan = copy.deepcopy(self.plan)
            e=plan["evidence"][0]
            self.observations=[self.obs]
            if case=="observation": e["observation_id"]="missing"
            elif case=="digest": e["observation_sha256"]="wrong"
            elif case=="region": e["region_index"]=2
            elif case=="reading": e["reading"]="not present"
            elif case=="folio": e["page_label"]="wrong"
            else:
                revision=copy.deepcopy(self.obs)
                revision.update(observation_id="evidence-2",supersedes="evidence-1")
                self.observations.append(revision)
            with self.subTest(case=case),self.assertRaises(ValueError):
                self.stage([plan])
        self.observations=[self.obs]
        del self.files[self.fr_path]
        with self.assertRaises(ValueError):
            self.stage([self.plan])

    def test_reject_tampered_receipt_and_missing_map(self):
        delta=self.stage([self.plan])
        self.files.update(delta)
        events=parse_ledger(delta[LEDGER])
        events[0]["progress"]["migration_review_flags"]=[]
        self.files[LEDGER]=encode_ledger(events)
        with self.assertRaises(ValueError):
            self.stage([self.plan])
        self.files[LEDGER]=delta[LEDGER]
        del self.files[self.map_path]
        with self.assertRaisesRegex(ValueError,"map differs"):
            self.stage([self.plan])

    def test_whole_cohort_rejected_if_later_proposal_fails(self):
        before=copy.deepcopy(self.files)
        with self.assertRaises(ValueError):
            self.stage([self.plan,self.plan])
        self.assertEqual(self.files,before)


if __name__=="__main__":
    unittest.main()
