import copy
import unittest

from scripts.prepare_isbe_clean_correction import digest
from scripts.record_isbe_documentary_comparisons import CHECKS
from scripts.record_isbe_unit_comparisons import evaluate,version,decode,encode
from scripts.stage_isbe_correction_revisions import json_line
from tests.test_prepare_isbe_independent_units import IndependentUnitTests


class UnitComparisonTests(IndependentUnitTests):
    def context(self):
        return {"nav":self.nav,"observations":self.observations,
                "articles":self.articles,"inventory":{i:{"source_markdown_sha256":"fixture",
                "target_markdown_sha256":None} for i in self.articles}}

    def review(self,unit,eid="r1",reviewer="first",outcome="compared",supersedes=None):
        return {"unit_id":unit["unit_id"],"unit_event_id":unit["event_id"],"event_id":eid,
                "supersedes":supersedes,"reviewer":reviewer,"notes":"Synthetic test",
                "correction_id":None,"outcome":outcome,"version":version(unit,{}),
                "observation_count":len(self.observations),
                "observation_prefix_sha256":digest("".join(json_line(r)+"\n" for r in self.observations)),
                "evidence":unit["evidence"],"checks":{k:{"status":"matches","notes":"fixture"} for k in CHECKS},
                "unresolved":[]}

    def test_restored_and_nonarticle_distinct_passes(self):
        preface=self.event_for(self.non,"retain_non_article")
        first=self.review(self.event)
        second=self.review(self.event,"r2","second","independently_validated","r1")
        third=self.review(preface,"r3")
        result=evaluate(self.context(),[self.event,preface],[],decode(encode([first,second,third])))
        self.assertEqual(result["counts"],{"compared":1,"independently_validated":1})
        self.assertFalse(result["publication_permitted"])
        self.assertFalse(result["historical_fidelity_machine_certified"])

    def test_stale_and_wrong_review(self):
        first=self.review(self.event)
        second=self.review(self.event,"r2","first","independently_validated","r1")
        with self.assertRaises(ValueError):
            evaluate(self.context(),[self.event],[],[first,second])
        newer=copy.deepcopy(self.obs)
        newer.update(observation_id="newer",supersedes="one")
        self.observations.append(newer)
        self.assertEqual(evaluate(self.context(),[self.event],[],[first])["counts"],
                         {"stale":1,"unread":1})


if __name__=="__main__":
    unittest.main()
