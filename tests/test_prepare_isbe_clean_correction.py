import copy
import tempfile
import unittest
from pathlib import Path

from scripts.inventory_markdown_migration import SOURCE
from scripts.isbe_translation_jsonl import render, slots
from scripts.markdown_translation_bridge import compile_loaded_draft
from scripts.migrate_isbe_manuscripts import english_markdown, record, reconstruct_english
from scripts.prepare_isbe_clean_correction import digest, plan_correction
from scripts.select_translation_pilot import stable_xml_fingerprint
from scripts.validate_translation_identity import read_body, XML_ID
from tests.test_export_tei_markdown_corpus import specimen


def proposal(article,clean,fr,key,after,target):
    row=record(article)
    old={(n,p):v for n,p,v in slots(row)}
    n,p=key
    units={}
    if fr is not None:
        patch,_=compile_loaded_draft(row,article,fr)
        units={(u["node"],u["part"]):u for u in patch["articles"][0]["units"]}
    return {"article_id":row["article_id"],"correction_id":"synthetic-only",
            "source_article_sha256_before":row["source_article_sha256"],
            "source_markdown_sha256_before":digest(clean),
            "french_draft_exists":fr is not None,
            "french_markdown_sha256_before":digest(fr) if fr is not None else None,
            "rationale":"Synthetic correction test; no historical reading asserted",
            "evidence":[{"observation_id":"synthetic","witness_sha256":"synthetic",
                         "page_label":"synthetic","reading":"synthetic"}],
            "changes":[{"node":n,"part":p,"before":old[key],"after":after}],
            "french_sync":[{"node":n,"part":p,"before":units[key]["target"],
                            "after":target,"comparison_notes":"Synthetic comparison"}]
                          if fr is not None else None}


class CleanCorrectionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        path=Path(self.temp.name)/"source.xml"
        specimen(path)
        _,body=read_body(path)
        self.article=body[0]
        self.row=record(self.article)
        self.clean=english_markdown(self.article,self.row)
        self.fr=render(self.row,["French "+s[2] for s in slots(self.row)])
        n,p,old=next(s for s in slots(self.row) if s[2]=="In the ")
        self.key=(n,p)
        self.plan=proposal(self.article,self.clean,self.fr,self.key,
                           "In a ","French In a ")

    def tearDown(self):
        self.temp.cleanup()

    def test_candidate_bundle_keeps_original_and_invalidates_review(self):
        fp=stable_xml_fingerprint(self.article)
        result=plan_correction(self.article,self.clean,self.fr,self.plan)
        receipt=result["receipt"]
        self.assertEqual(stable_xml_fingerprint(self.article),fp)
        self.assertNotEqual(receipt["source_article_sha256_after"],fp)
        self.assertIn("French In a ",result["french_markdown"])
        self.assertFalse(receipt["editorial_approval"])
        self.assertEqual(receipt["comparative_review"],"stale_requires_full_review")
        self.assertTrue(receipt["legacy_review_flags_must_be_retained"])
        with self.assertRaises(ValueError):
            reconstruct_english(self.article,self.row,result["clean_markdown"])

    def test_undrafted_no_translation(self):
        plan=proposal(self.article,self.clean,None,self.key,"In a ",None)
        result=plan_correction(self.article,self.clean,None,plan)
        self.assertIsNone(result["french_markdown"])
        self.assertEqual(result["receipt"]["french_synchronization"],"not_applicable")
        plan["french_sync"]=[]
        with self.assertRaises(ValueError):
            plan_correction(self.article,self.clean,None,plan)

    def test_negative_controls(self):
        for failure in ("source_hash","target_hash","before","evidence","missing_sync",
                        "unrelated_sync","protected","empty","duplicate","structural"):
            p=copy.deepcopy(self.plan)
            if failure=="source_hash":
                p["source_markdown_sha256_before"]="bad"
            elif failure=="target_hash":
                p["french_markdown_sha256_before"]="bad"
            elif failure=="before":
                p["changes"][0]["before"]="bad"
            elif failure=="evidence":
                p["evidence"]=[]
            elif failure=="missing_sync":
                p["french_sync"]=[]
            elif failure=="unrelated_sync":
                p["french_sync"][0]["node"]=1
            elif failure=="protected":
                p["changes"][0]["node"]=3
            elif failure=="empty":
                p["changes"][0]["after"]=""
            elif failure=="duplicate":
                p["changes"]*=2
            else:
                p["changes"][0]["after"]="."
            with self.subTest(failure=failure),self.assertRaises(ValueError):
                plan_correction(self.article,self.clean,self.fr,p)
        with self.assertRaises(ValueError):
            plan_correction(self.article,self.clean,None,self.plan)

    def test_restored_script_must_survive(self):
        for script in ("λόγος","שלום","عرب"):
            p=copy.deepcopy(self.plan)
            p["changes"][0]["after"]="In a "+script+" "
            with self.assertRaises(ValueError):
                plan_correction(self.article,self.clean,self.fr,p)
            p["french_sync"][0]["after"]="French In a "+script+" "
            result=plan_correction(self.article,self.clean,self.fr,p)
            self.assertIn(script,result["french_markdown"])

    @unittest.skipUnless(Path("editions/fr/isbe-e78e1f91782c8aaaffae.md").is_file(),
                         "Migrated real manuscripts are research branch only")
    def test_real_existing_draft_non_editorial_pilot(self):
        ident="isbe-e78e1f91782c8aaaffae"
        _,body=read_body(SOURCE)
        article=next(a for a in body if a.get(XML_ID)==ident)
        clean_path=Path("editions/en/classic")/(ident+".md")
        fr_path=Path("editions/fr")/(ident+".md")
        clean=clean_path.read_text(encoding="utf-8")
        fr=fr_path.read_text(encoding="utf-8")
        row=record(article)
        n,p,old=next(s for s in slots(row) if "general word" in s[2])
        patch,_=compile_loaded_draft(row,article,fr)
        target=next(u["target"] for u in patch["articles"][0]["units"]
                    if (u["node"],u["part"])==(n,p))
        # Deliberately artificial sentinel, in memory only, not a print reading.
        candidate=proposal(article,clean,fr,(n,p),old+" SYNTHETIC TEST ",
                           target+" SYNTHETIC TEST ")
        result=plan_correction(article,clean,fr,candidate)
        self.assertIn("SYNTHETIC TEST",result["clean_markdown"])
        self.assertIn("SYNTHETIC TEST",result["french_markdown"])
        self.assertEqual(clean_path.read_text(encoding="utf-8"),clean)
        self.assertEqual(fr_path.read_text(encoding="utf-8"),fr)
        self.assertFalse(result["receipt"]["documentary_evidence_verified"])


if __name__=="__main__":
    unittest.main()
