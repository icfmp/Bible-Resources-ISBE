import unittest
from pathlib import Path

from scripts.index_isbe_page_navigation import build, build_index


def fixture():
    status = "provisional_consecutive_heading_interval"
    counts = {status: 1, "unlocated": 1}
    gap = None
    row = {"article_id": "id-a", "source_key": "A", "volume": "1",
           "status": status, "heading_candidate": {"page": 1},
           "extract": {"first_page": 1, "last_page": 2,
                       "file": "v1/p0001-0002.pdf", "whole_article_candidate": True},
           "visual_boundary_verified": False, "documentary_clean_verified": False}
    other = {**row, "article_id": "id-b", "source_key": "B", "status": "unlocated",
             "heading_candidate": None, "extract": None}
    index = {"source_sha256": "source", "known_scan_gap": gap,
             "volumes": {"1": {"witness": {"pdf_sha256": "pdf"}}},
             "articles_total": 2, "status_counts": counts, "articles": [row, other]}
    locator = lambda f, p, o: {"file": f, "local_page": p, "origin": o}
    receipt = {"source_clean_tei_sha256": "source", "known_missing_printed_folios": gap,
               "articles_total": 2, "article_status_counts": counts,
               "physical_pages": 3, "volumes": {"1": {"pages_total": 3,
               "original_sha256": "pdf", "page_locator": {
                   "1": locator("witnesses/print/extracts/v1/p0001-0002.pdf", 1, "existing"),
                   "2": locator("witnesses/print/extracts/v1/p0001-0002.pdf", 2, "existing"),
                   "3": locator("witnesses/print/page-supplement/v1/p0003-0003.pdf", 1, "supplement"),
               }}}}
    return index, receipt


class PageNavigationTests(unittest.TestCase):
    def test_reverse_links_and_unassigned_not_non_article(self):
        index, receipt = fixture()
        result = build_index(index, receipt)
        self.assertEqual(result["articles"]["id-a"]["candidate_pages"], [1, 2])
        self.assertEqual(result["articles"]["id-b"]["candidate_pages"], [])
        pages = result["volumes"]["1"]["pages"]
        self.assertEqual(pages["2"]["article_candidates"], ["id-a"])
        self.assertEqual(pages["3"]["candidate_coverage"], "unassigned")
        self.assertEqual(pages["3"]["non_article_status"], "not_assessed")
        self.assertEqual(result["summary"]["candidate_page_links"], 2)
        self.assertFalse(result["publication_permitted"])

    def test_reject_drift_and_missing_pages(self):
        index, receipt = fixture()
        receipt["source_clean_tei_sha256"] = "wrong"
        with self.assertRaises(ValueError):
            build_index(index, receipt)
        index, receipt = fixture()
        del receipt["volumes"]["1"]["page_locator"]["2"]
        with self.assertRaises(ValueError):
            build_index(index, receipt)

    def test_reject_invalid_locator_and_duplicate_article(self):
        index, receipt = fixture()
        receipt["volumes"]["1"]["page_locator"]["2"]["local_page"] = 1
        with self.assertRaises(ValueError):
            build_index(index, receipt)
        index, receipt = fixture()
        index["articles"][1]["article_id"] = "id-a"
        with self.assertRaises(ValueError):
            build_index(index, receipt)

    def test_reject_false_whole_interval_and_unexpected_approval(self):
        index, receipt = fixture()
        index["articles"][0]["extract"]["whole_article_candidate"] = False
        with self.assertRaises(ValueError):
            build_index(index, receipt)
        index, receipt = fixture()
        index["articles"][0]["visual_boundary_verified"] = True
        with self.assertRaises(ValueError):
            build_index(index, receipt)

    def test_gap_guard_overrides_provisional_interval_status(self):
        index, receipt = fixture()
        index["articles"][0]["known_scan_gap_near_extract"] = True
        index["articles"][0]["extract"]["whole_article_candidate"] = False
        result = build_index(index, receipt)
        self.assertFalse(result["articles"]["id-a"]["whole_article_candidate"])
        self.assertEqual(result["summary"]["gap_guarded_intervals"], 1)

    @unittest.skipUnless(Path("witnesses/print/page-supplement/RECEIPT.json").is_file(),
                         "Retained witnesses are available only on research branch")
    def test_real_corpus(self):
        result = build(Path("."))
        self.assertEqual(result["summary"]["physical_pages"], 3715)
        self.assertEqual(result["summary"]["articles"], 9380)
        self.assertEqual(result["summary"]["article_status_counts"],
                         {"unlocated": 2164, "provisional_consecutive_heading_interval": 5743,
                          "heading_page_only_unresolved_extent": 1473})
        self.assertEqual(result["summary"]["candidate_page_links"], 8789)
        self.assertEqual(result["summary"]["pages_without_article_candidates"], 1513)
        self.assertEqual(result["summary"]["whole_article_candidates"], 5740)
        self.assertEqual(result["summary"]["gap_guarded_intervals"], 3)
        self.assertEqual(result["summary"]["documentary_clean_approvals"], 0)
        self.assertEqual(result["summary"]["non_article_pages_assessed"], 0)


if __name__ == "__main__":
    unittest.main()
