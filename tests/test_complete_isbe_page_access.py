import unittest

from scripts.complete_isbe_page_access import plan_pages


def excerpt(v, first, last):
    return {"file": f"v{v}/p{first:04d}-{last:04d}.pdf",
            "first_page": first, "last_page": last}


class PageAccessTests(unittest.TestCase):
    def test_overlap_and_exact_complement(self):
        pages, ranges = plan_pages("1", 10, [excerpt("1", 2, 5), excerpt("1", 4, 4)], 2)
        self.assertEqual(ranges, [[1, 1], [6, 7], [8, 9], [10, 10]])
        self.assertEqual(set(pages), set(range(1, 11)))
        self.assertTrue(pages[4]["file"].endswith("p0004-0004.pdf"))
        self.assertEqual(pages[5]["local_page"], 4)
        self.assertEqual(pages[7]["local_page"], 2)

    def test_known_print_gap_not_bridged_by_new_extract(self):
        _, ranges = plan_pages("5", 80, [excerpt("5", 1, 77)], 8)
        self.assertEqual(ranges, [[78, 78], [79, 80]])

    def test_invalid_or_duplicate_interval_rejected(self):
        for bad in ([excerpt("1", 0, 3)], [excerpt("2", 1, 3)],
                    [excerpt("1", 1, 3), excerpt("1", 1, 3)]):
            with self.assertRaises(ValueError):
                plan_pages("1", 4, bad)

    def test_no_missing_pages(self):
        pages, ranges = plan_pages("1", 3, [excerpt("1", 1, 3)])
        self.assertEqual(ranges, [])
        self.assertEqual(pages[3]["local_page"], 3)
        self.assertTrue(all(p["origin"] == "existing" for p in pages.values()))


if __name__ == "__main__":
    unittest.main()
