import json
import tempfile
import unittest
from pathlib import Path

from scripts.prepare_isbe_revised_schema import prepare
from scripts.validate_translation_identity import sha256


class RevisedSchemaTests(unittest.TestCase):
    def test_exact_candidate_binding_and_no_fidelity_claim(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            (d/"candidate.xml").write_text("<candidate/>")
            pin=sha256(d/"candidate.xml")
            pilot={"candidate_sha256":pin,"publication_permitted":False,
                   "editorial_approval":False,"candidate_articles":2}
            profile={"source_xml_sha256":pin,"entry_count":2,
                     "profile_status":"candidate_subset_conformant",
                     "profile_rule_findings":{},"duplicate_xml_ids":[],"link_classes":{}}
            base=d/"base.json"
            base.write_text(json.dumps({"official_tei_p5":{"version":"4.12.0"}}))
            (d/"pilot.json").write_text(json.dumps(pilot))
            (d/"profile.json").write_text(json.dumps(profile))
            prepare(d,base)
            report=json.loads((d/"schema-profile.json").read_text())
            self.assertEqual(report["article_parity"],"NOT_ASSERTED")
            self.assertFalse(report["editorial_approval"])
            self.assertEqual(json.loads((d/"schema-manifest.json").read_text())["expected_candidate_sha256"],pin)
            (d/"candidate.xml").write_text("<changed/>")
            with self.assertRaises(ValueError):
                prepare(d,base)


if __name__=="__main__":
    unittest.main()
