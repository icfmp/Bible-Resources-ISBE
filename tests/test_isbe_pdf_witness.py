import tempfile
from pathlib import Path
import unittest

import pymupdf

from scripts.isbe_pdf_witness import locate_rows, extracts, copy_and_verify


def entry(i):
    return {"article_xml_id": f"a{i}", "key": f"KEY {i}"}


def report(i, first=None, last=None):
    return {"article_xml_id": f"a{i}", "article_key": f"KEY {i}",
            "ocr_start_pdf_page": first, "ocr_end_pdf_page": last,
            "status": "candidate" if first is not None else "unresolved"}


def line(page):
    return {"page": page, "column": "left", "y": 123.0}


class WitnessTests(unittest.TestCase):
    def test_shared_whole_page_and_unresolved_extent(self):
        rows = locate_rows([line(2), line(2), line(5)],
                           [entry(i) for i in range(4)], {0:0, 1:1, 3:2},
                           [report(0,2,2), report(1), report(2), report(3)], "1", 6)
        self.assertEqual(rows[0]["extract"]["file"], rows[1]["extract"]["file"])
        self.assertTrue(rows[0]["extract"]["whole_article_candidate"])
        self.assertFalse(rows[1]["extract"]["whole_article_candidate"])
        self.assertIsNone(rows[2]["extract"])
        self.assertFalse(rows[3]["visual_boundary_verified"])

    def test_gap_and_guarded_interval(self):
        rows = locate_rows([line(78), line(79)], [entry(0), entry(1)], {0:0,1:1},
                           [report(0,78,79), report(1)], "5", 760)
        self.assertTrue(rows[0]["known_scan_gap_near_extract"])
        self.assertFalse(rows[0]["extract"]["whole_article_candidate"])
        withheld = locate_rows([line(78),line(79)], [entry(0),entry(1)], {0:0,1:1},
                               [report(0),report(1)], "5",760)
        self.assertEqual(withheld[0]["extract"]["last_page"],78)
        self.assertEqual(withheld[0]["status"],"heading_page_only_unresolved_extent")

    def test_reject_inconsistent_span(self):
        with self.assertRaises(ValueError):
            locate_rows([line(2),line(3)], [entry(0),entry(1)], {0:0,1:1},
                        [report(0,2,4),report(1)], "1", 5)

    def test_exact_page_copy_deduplicated(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf = root / "source.pdf"
            with pymupdf.open() as doc:
                for i in range(3):
                    page = doc.new_page(width=320,height=480)
                    page.insert_text((30,40), f"Source page {i}")
                    if i == 1:
                        page.set_rotation(90)
                doc.save(pdf)
            rows = locate_rows([line(2),line(2)], [entry(0),entry(1)], {0:0,1:1},
                               [report(0,2,2),report(1)], "1",3)
            proof = extracts(pdf, rows, root/"out")
            self.assertEqual(proof["unique_extracts"],1)
            self.assertEqual(proof["excerpt_pages_verified"],1)
            self.assertEqual(proof["unassigned_pdf_pages"],[1,3])
            self.assertTrue(proof["page_geometry_raster_and_text_equal"])
            with pymupdf.open(root/"out/v1/p0002-0002.pdf") as doc:
                self.assertEqual(doc[0].rotation,90)
                self.assertIn("Source page 1", doc[0].get_text())
            with pymupdf.open(pdf) as doc, self.assertRaises(ValueError):
                copy_and_verify(doc, 2, 4, root/"wrong.pdf", {})


if __name__ == "__main__":
    unittest.main()
