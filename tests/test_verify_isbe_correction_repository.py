import subprocess
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

from scripts.verify_isbe_correction_repository import (
    candidate_commit, git, verify_repository, revised_xml,
)
from scripts.inventory_markdown_migration import SOURCE
from scripts.validate_translation_identity import read_body


class CandidateGitTests(unittest.TestCase):
    def test_isolated_commit_readback_and_head_lease(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            git(root,"init","-q")
            git(root,"config","user.name","Synthetic test")
            git(root,"config","user.email","fixture@example.invalid")
            (root/"en.md").write_text("before",encoding="utf-8")
            (root/"fr.md").write_text("avant",encoding="utf-8")
            git(root,"add",".")
            git(root,"commit","-qm","baseline")
            head=git(root,"rev-parse","HEAD").decode().strip()
            with self.assertRaises(ValueError):
                candidate_commit(root,"0"*40,{"en.md":"after"},"fixture")
            delta={"en.md":"after","fr.md":"après","evidence.json":"{}\n"}
            result=candidate_commit(root,head,delta,"synthetic test only")
            self.assertFalse(result["ref_updated"])
            self.assertEqual(git(root,"rev-parse","HEAD").decode().strip(),head)
            for name,text in delta.items():
                self.assertEqual(git(root,"show",result["candidate_commit"]+":"+name),text.encode())
            self.assertEqual((root/"en.md").read_text(),"before")
            self.assertEqual((root/"fr.md").read_text(),"avant")
            self.assertFalse((root/"evidence.json").exists())
            with self.assertRaises(ValueError):
                candidate_commit(root,head,{"../bad":"invalid"},"fixture")
            (root/"en.md").write_text("dirty",encoding="utf-8")
            with self.assertRaises(ValueError):
                candidate_commit(root,head,delta,"fixture")

    @unittest.skipUnless(Path("editorial/corrections/revisions.jsonl").is_file() and
                         Path("witnesses/print/page-supplement/RECEIPT.json").is_file(),
                         "Migrated real corpus is research branch only")
    def test_real_inventory_and_reconstruction(self):
        context=verify_repository(Path("."))
        self.assertEqual(context["summary"]["source_articles"],9380)
        self.assertEqual(context["summary"]["french_drafts"],5436)
        rebuilt=revised_xml(context)
        if not context["states"]:
            original,_=read_body(SOURCE)
            self.assertEqual(ET.tostring(rebuilt),ET.tostring(original))


if __name__=="__main__":
    unittest.main()
