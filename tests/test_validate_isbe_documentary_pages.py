import copy
import unittest
from pathlib import Path

from scripts.validate_isbe_documentary_pages import RECEIPT, load_ledger, summarize
from tests.test_index_isbe_page_navigation import fixture
from scripts.index_isbe_page_navigation import build_index


def navigation():
    index, receipt = fixture()
    return build_index(index, receipt)


def region(kind="article", ident="id-a", starts=True, ends=True):
    return {"kind": kind, "unit_id": ident, "label": "fixture", "notes": "fixture",
            "bbox": [0.1, 0.1, 0.5, 0.9], "starts": starts, "ends": ends}


def observation(nav, page, ident, r):
    v = nav["volumes"]["1"]
    return {"observation_id": ident, "supersedes": None,
            "volume": "1", "page": page, "original_sha256": v["original_sha256"],
            "locator": v["pages"][str(page)]["locator"], "observer": "synthetic fixture",
            "inspection_notes": "Synthetic evidence", "review_extent": "whole_page",
            "coverage_notes": "Fixture coverage",
            "printed_folio": {"status": "observed", "label": str(page), "notes": "fixture"},
            "regions": [r]}


class DocumentaryLedgerTests(unittest.TestCase):
    def test_empty_ledger_approves_nothing(self):
        result = summarize(navigation(), [])
        self.assertEqual(result["pages_not_observed"], 3)
        self.assertEqual(result["documentary_clean_approvals"], 0)

    def test_multiple_pages_and_revision_history(self):
        nav = navigation()
        a = observation(nav, 1, "one", region(ends=False))
        b = observation(nav, 2, "two", region(starts=False))
        self.assertEqual(summarize(nav,[a,b])["article_boundaries_complete_observed"], 1)
        rev = copy.deepcopy(b)
        rev.update(observation_id="three", supersedes="two", review_extent="partial")
        result = summarize(nav,[a,b,rev])
        self.assertEqual(result["observations"], 3)
        self.assertEqual(result["pages_observed"], 2)
        self.assertEqual(result["article_boundaries_complete_observed"], 0)

    def test_missing_page_and_known_gap_block_complete_boundary(self):
        nav = navigation()
        a = observation(nav, 1, "one", region(ends=False))
        b = observation(nav, 3, "two", region(starts=False))
        self.assertEqual(summarize(nav,[a,b])["article_boundaries_complete_observed"], 0)
        b = observation(nav, 2, "two", region(starts=False))
        nav["known_missing_printed_folios"] = {"volume": "1", "before_pdf_page": 1, "after_pdf_page": 2}
        self.assertTrue(summarize(nav,[a,b])["units"]["id-a"]["crosses_known_scan_gap"])
        self.assertEqual(summarize(nav,[a,b])["article_boundaries_complete_observed"], 0)

    def test_article_continues_across_observed_plate_or_blank_page(self):
        nav = navigation()
        first = observation(nav, 1, "one", region(ends=False))
        last = observation(nav, 3, "three", region(starts=False))
        plate = observation(nav, 2, "two", region("non_article", "non_article:plate"))
        blank = {**plate, "regions": [], "blank_page": True}
        incomplete = {**plate, "review_extent": "partial"}
        unmapped = {**plate, "regions": [region("printed_only", "printed_only:title")]}
        for page, complete in [(plate, 1), (blank, 1), (incomplete, 0), (unmapped, 0)]:
            with self.subTest(page=page):
                result = summarize(nav, [first, page, last])
                self.assertEqual(result["article_boundaries_complete_observed"], complete)

    def test_classifications_are_distinct(self):
        nav = navigation()
        row = observation(nav, 1, "one", region("non_article","non_article:preface"))
        row["regions"] += [region("printed_only","printed_only:heading"),
                           region("unresolved",None,False,False)]
        result = summarize(nav,[row])
        self.assertEqual(result["unit_counts"], {"non_article":1,"printed_only":1})
        self.assertEqual(result["pages_with_unresolved_regions"],1)
        self.assertEqual(result["documentary_clean_approvals"],0)

    def test_negative_controls(self):
        nav = navigation()
        for change in ("witness","rectangle","identity","revision","coverage","folio"):
            row = observation(nav,1,"one",region())
            if change == "witness":
                row["original_sha256"] = "wrong"
            elif change == "rectangle":
                row["regions"][0]["bbox"] = [0,0,2,1]
            elif change == "identity":
                row["regions"][0]["unit_id"] = "unknown"
            elif change == "revision":
                row["supersedes"] = "unknown"
            elif change == "coverage":
                row["coverage_notes"] = ""
            else:
                row["printed_folio"]["status"] = "uncertain"
            with self.subTest(change=change), self.assertRaises(ValueError):
                summarize(nav,[row])

    def test_conflicting_boundaries_rejected(self):
        nav = navigation()
        a = observation(nav,1,"one",region())
        b = observation(nav,2,"two",region())
        with self.assertRaises(ValueError):
            summarize(nav,[a,b])

    @unittest.skipUnless(RECEIPT.is_file(), "Retained witnesses are research branch only")
    def test_real_ledger(self):
        result = load_ledger(Path("."))
        self.assertEqual(result["physical_pages"],3715)
        self.assertEqual(result["documentary_clean_approvals"],0)


if __name__ == "__main__":
    unittest.main()
