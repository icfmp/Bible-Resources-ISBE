import copy
import unittest
from pathlib import Path

from scripts.prepare_isbe_clean_correction import digest
from scripts.record_isbe_documentary_comparisons import CHECKS,LEDGER as COMPARISONS,decode,encode,evaluate,evidence_snapshot,versions
from scripts.stage_isbe_correction_revisions import LEDGER,json_line,parse_ledger
from tests.test_stage_isbe_correction_revisions import RevisionTests


class ComparisonTests(RevisionTests):
    def context(self):
        return {"articles":self.articles,"inventory":self.inventory,"nav":self.nav,
                "observations":self.observations,"ledger":self.files[LEDGER],
                "stale_article_corrections":[]}

    def event(self,context,eid="one",reviewer="first reviewer",outcome="compared",supersedes=None):
        history=versions(context,parse_ledger(context["ledger"]))[self.ident]
        cid=next(reversed(history))
        _,refs=evidence_snapshot(self.nav,self.observations)
        return {"article_id":self.ident,"event_id":eid,"reviewer":reviewer,
                "outcome":outcome,"supersedes":supersedes,"notes":"Synthetic comparison",
                "correction_id":cid,"version":history[cid],
                "observation_count":len(self.observations),
                "observation_prefix_sha256":digest("".join(json_line(r)+"\n" for r in self.observations)),
                "evidence":refs[self.ident],"checks":{k:{"status":"matches","notes":"Synthetic fixture"} for k in CHECKS},
                "unresolved":[]}

    def test_two_distinct_passes_and_no_automatic_approval(self):
        context=self.context()
        self.assertEqual(evaluate(context,[])["counts"],{"unread":1})
        first=self.event(context)
        second=self.event(context,"two","second reviewer","independently_validated","one")
        self.assertEqual(evaluate(context,[first])["counts"],{"compared":1})
        report=evaluate(context,decode(encode([first,second])))
        self.assertEqual(report["recorded_independent_validations"],1)
        self.assertFalse(report["historical_fidelity_machine_certified"])
        self.assertFalse(report["publication_permitted"])

    def test_changes_make_comparison_stale(self):
        context=self.context()
        first=self.event(context)
        self.files.update(self.stage([self.plan]))
        self.assertEqual(evaluate(self.context(),[first])["counts"],{"stale":1})
        newer=copy.deepcopy(self.obs)
        newer.update(observation_id="newer",supersedes=self.obs["observation_id"])
        self.observations.append(newer)
        self.assertEqual(evaluate(context,[first])["counts"],{"stale":1})

    def test_reject_incomplete_or_same_reviewer(self):
        context=self.context()
        first=self.event(context)
        for case in ("same_reviewer","no_first","evidence","check","issues","digest"):
            p=self.event(context,"two","second reviewer","independently_validated","one")
            events=[first,p]
            if case=="same_reviewer": p["reviewer"]="First Reviewer"
            elif case=="no_first": events=[p];p["supersedes"]=None
            elif case=="evidence": p["evidence"]=[]
            elif case=="check": p["checks"]["references"]["status"]="not_checked"
            elif case=="issues": p["unresolved"]=["uncertain reading"]
            else: p["version"]["source_markdown_sha256"]="wrong"
            with self.subTest(case=case),self.assertRaises(ValueError):
                evaluate(context,events)

    @unittest.skipUnless(Path("witnesses/print/page-supplement/RECEIPT.json").is_file()
                         and Path(COMPARISONS).is_file(),"Research corpus only")
    def test_real_empty_comparison_ledger(self):
        from scripts.integrate_isbe_candidate import verify_complete_repository
        context=verify_complete_repository(Path("."))
        result=evaluate(context,decode(Path(COMPARISONS).read_text()))
        self.assertEqual(result["article_count"],9380)
        self.assertEqual(result["recorded_independent_validations"],0)


if __name__=="__main__":
    unittest.main()
