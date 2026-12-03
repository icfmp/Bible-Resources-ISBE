import unittest
from pathlib import Path

from scripts.prepare_isbe_documentary_cohorts import build_queue,from_repository
from tests.test_validate_isbe_documentary_pages import navigation,observation,region


class DocumentaryCohortTests(unittest.TestCase):
    def test_exact_page_and_article_coverage_including_unassigned(self):
        nav=navigation()
        q=build_queue(nav,[],2)
        self.assertEqual([c["cohort_id"] for c in q["cohorts"]],["v1-p0001-0002","v1-p0003-0003"])
        self.assertEqual(q["cohorts"][1]["pages"][0]["provisional_article_candidates"],[])
        self.assertEqual(q["summary"]["articles"],2)
        self.assertEqual(q["article_reconciliation"][1]["candidate_cohorts"],[])
        self.assertEqual(q["summary"]["unread_pages"],3)
        self.assertEqual(q["next_page_cohort"],"v1-p0001-0002")

    def test_gap_split_and_resume_no_inferred_approval(self):
        nav=navigation()
        nav["known_missing_printed_folios"]={"volume":"1","before_pdf_page":1,"after_pdf_page":2}
        a=observation(nav,1,"a",region())
        q=build_queue(nav,[a],20)
        self.assertEqual([c["page_count"] for c in q["cohorts"]],[1,2])
        self.assertEqual(q["next_page_cohort"],"v1-p0002-0003")
        self.assertEqual(q["summary"]["documentary_clean_approvals"],0)
        self.assertEqual(q["article_reconciliation"][0]["boundary_status"],"complete_observed")
        self.assertEqual(q["article_reconciliation"][0]["documentary_comparison_status"],"not_certified_by_queue")

    def test_partial_and_unresolved_are_visible(self):
        nav=navigation()
        a=observation(nav,1,"a",region("unresolved",None,False,False))
        a["review_extent"]="partial"
        q=build_queue(nav,[a],1)
        self.assertEqual(q["cohorts"][0]["status"],"in_progress")
        self.assertTrue(q["cohorts"][0]["pages"][0]["unresolved_regions"])
        self.assertEqual(q["summary"]["partial_pages_reviewed"],1)

    @unittest.skipUnless(Path("witnesses/print/page-supplement/RECEIPT.json").is_file(),
                         "Research branch only")
    def test_real_corpus(self):
        q=from_repository(Path("."))
        self.assertEqual(q["summary"]["physical_pages"],3715)
        self.assertEqual(q["summary"]["articles"],9380)
        self.assertEqual(q["summary"]["cohorts"],sum(
            (n+19)//20 for n in [714,739,756,746,78,682]))
        self.assertEqual(q["summary"]["documentary_clean_approvals"],0)


if __name__=="__main__":
    unittest.main()
