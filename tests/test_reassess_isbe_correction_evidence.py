import copy
import unittest

from scripts.prepare_isbe_clean_correction import digest
from scripts.reassess_isbe_correction_evidence import effective_evidence,stale_ids,encode,decode
from scripts.stage_isbe_correction_revisions import LEDGER,parse_ledger,json_line,observation_digest
from tests.test_stage_isbe_correction_revisions import RevisionTests


class ReassessmentTests(RevisionTests):
    def fixture_reassessment(self):
        correction=parse_ledger(self.stage([self.plan])[LEDGER])[0]
        newer=copy.deepcopy(self.obs)
        newer.update(observation_id="evidence-new",supersedes=self.obs["observation_id"])
        self.observations.append(newer)
        evidence=copy.deepcopy(correction["proposal"]["evidence"])
        evidence[0].update(observation_id=newer["observation_id"],observation_sha256=observation_digest(newer))
        event={"correction_id":correction["receipt"]["correction_id"],
               "article_id":self.ident,"event_id":"reassessment-1","supersedes":None,
               "correction_event_sha256":digest(json_line(correction)),
               "decision":"reaffirm_same_correction","comparison_notes":"Synthetic comparison",
               "reviewer":"Synthetic test","editorial_approval":False,
               "observation_count":len(self.observations),
               "observation_prefix_sha256":digest("".join(json_line(r)+"\n" for r in self.observations)),
               "evidence":evidence}
        return correction,event

    def test_reassessment_preserves_exact_correction_and_detects_later_staleness(self):
        correction,event=self.fixture_reassessment()
        before=copy.deepcopy(correction)
        prior=effective_evidence([correction],[],self.nav,self.observations)
        self.assertEqual(stale_ids(prior,self.observations),[event["correction_id"]])
        effective=effective_evidence([correction],decode(encode([event])),self.nav,self.observations)
        self.assertEqual(stale_ids(effective,self.observations),[])
        self.assertEqual(correction,before)
        newer=copy.deepcopy(self.observations[-1])
        newer.update(observation_id="evidence-newer",supersedes="evidence-new")
        self.observations.append(newer)
        effective=effective_evidence([correction],[event],self.nav,self.observations)
        self.assertEqual(stale_ids(effective,self.observations),[event["correction_id"]])

    def test_reject_stale_wrong_or_conflicting_reassessment(self):
        correction,event=self.fixture_reassessment()
        for case in ("digest","reading","snapshot","approval","supersedes","obsolete"):
            p=copy.deepcopy(event)
            if case=="digest": p["correction_event_sha256"]="wrong"
            elif case=="reading": p["evidence"][0]["reading"]="not in corrected text"
            elif case=="snapshot": p["observation_prefix_sha256"]="wrong"
            elif case=="approval": p["editorial_approval"]=True
            elif case=="supersedes": p["supersedes"]="missing"
            else: p["evidence"]=correction["proposal"]["evidence"]
            with self.subTest(case=case),self.assertRaises(ValueError):
                effective_evidence([correction],[p],self.nav,self.observations)


if __name__=="__main__":
    unittest.main()
