import hashlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import validate_official_tei_p5 as gate


class OfficialSchemaAcquisitionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.rng_url = next(u for u, n in gate.TEI_SCHEMA_URLS.items()
                            if n == "tei_all.rng")
        self.sch_url = next(u for u, n in gate.TEI_SCHEMA_URLS.items()
                            if n == "tei_all.isosch")

    def test_primary_bytes_must_match(self):
        with patch.object(gate, "download", side_effect=lambda u, p: p.write_bytes(b"bad")) as dl:
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                gate.get(self.rng_url, self.root / "tei_all.rng", "0" * 64)
            self.assertEqual(dl.call_count, 1)

    def test_official_archive_reused_and_only_exact_bytes_accepted(self):
        calls = []
        def download(url, path, **kwargs):
            calls.append(url)
            if url != gate.TEI_RELEASE_ARCHIVE:
                path.write_bytes(b"incomplete")
                raise subprocess.CalledProcessError(28, "curl")
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("wrong/tei_all.rng", b"wrong")
                archive.writestr("release/tei_all.rng", b"rng")
                archive.writestr("release/tei_all.isosch", b"sch")
        with patch.object(gate, "download", side_effect=download):
            for url, name, data in [(self.rng_url, "tei_all.rng", b"rng"),
                                    (self.sch_url, "tei_all.isosch", b"sch")]:
                dest = self.root / name
                gate.get(url, dest, hashlib.sha256(data).hexdigest())
                self.assertEqual(dest.read_bytes(), data)
        self.assertEqual(calls.count(gate.TEI_RELEASE_ARCHIVE), 1)

    def test_archive_wrong_bytes_fail_closed(self):
        with zipfile.ZipFile(self.root / "tei-4.12.0-release.zip", "w") as archive:
            archive.writestr("tei_all.rng", b"wrong")
        with patch.object(gate, "download", side_effect=subprocess.CalledProcessError(28, "curl")):
            dest = self.root / "tei_all.rng"
            with self.assertRaisesRegex(ValueError, "No SHA-256-matching"):
                gate.get(self.rng_url, dest, "0" * 64)
            self.assertFalse(dest.exists())

    def test_unpinned_or_unrelated_url_has_no_fallback(self):
        with patch.object(gate, "download", side_effect=subprocess.CalledProcessError(28, "curl")) as dl:
            for url, expected in [(self.rng_url, None),
                                  ("https://example.test/tei_all.rng", "0" * 64)]:
                with self.assertRaises(subprocess.CalledProcessError):
                    gate.get(url, self.root / "test", expected)
            self.assertEqual(dl.call_count, 2)


if __name__ == "__main__":
    unittest.main()
