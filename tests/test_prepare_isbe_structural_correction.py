import copy
import unittest
from xml.etree import ElementTree as ET

from scripts.export_tei_markdown_corpus import original_nodes
from scripts.isbe_translation_jsonl import slots
from scripts.migrate_isbe_manuscripts import record
from scripts.prepare_isbe_clean_correction import digest
from scripts.prepare_isbe_structural_correction import structural_delta,plan_structural_correction,target_units
from scripts.stage_isbe_correction_revisions import observation_digest,parse_ledger,LEDGER
from scripts.validate_translation_identity import TEI
from tests.test_stage_isbe_correction_revisions import RevisionTests


class StructuralCorrectionTests(RevisionTests):
    def structural_plan(self):
        old=original_nodes(self.article)
        revised=copy.deepcopy(self.article)
        # New paragraph before the existing note; protected reference corrected.
        ref=revised.find(".//"+TEI+"ref")
        ref.set("cRef","Jn.1.2")
        ref.text="Joh 1:2"
        revised.insert(2,ET.Element(TEI+"p"))
        revised[2].text="Synthetic restored paragraph."
        new=original_nodes(revised)
        mapping=list(range(len(old)))
        mapping[-1]+=1
        changes=structural_delta(old,new,mapping)
        old_units=target_units(self.article,record(self.article),self.fr)
        new_slots={(n,p):v for n,p,v in slots(record(revised))}
        changed_old={c["before"]["ordinal"] for c in changes if c["before"] is not None}
        changed_new={c["after"]["ordinal"] for c in changes if c["after"] is not None}
        groups=[]
        auto=set()
        for (n,p),u in old_units.items():
            j=mapping[n]
            if n not in changed_old and j not in changed_new and new_slots.get((j,p))==u["source"]:
                auto.add((j,p))
            else:
                groups.append({"before":[{"node":n,"part":p,"target":u["target"]}],
                               "after":[{"node":j,"part":p,"target":u["target"]}],
                               "comparison_notes":"Synthetic explicit comparison"})
                auto.add((j,p))
        for (n,p),source in new_slots.items():
            if (n,p) not in auto:
                groups.append({"before":[],"after":[{"node":n,"part":p,"target":"French "+source}],
                               "comparison_notes":"Synthetic restoration"})
        plan=copy.deepcopy(self.plan)
        plan.pop("changes")
        plan.pop("french_sync")
        plan.update(kind="structural",source_map_after=new,node_mapping=mapping,
                    structural_changes=changes,french_slot_groups=groups)
        plan["evidence"]=[{"observation_id":"evidence-1","observation_sha256":observation_digest(self.obs),
                           "witness_sha256":self.obs["original_sha256"],"page_label":"1",
                           "reading":"Synthetic printed context","region_index":0,
                           "change_id":c["change_id"],"reading_kind":"context",
                           "comparison_notes":"Synthetic source comparison"}
                          for c in changes]
        return plan

    def test_insert_paragraph_and_correct_protected_reference(self):
        plan=self.structural_plan()
        delta=self.stage([plan])
        event=parse_ledger(delta[LEDGER])[0]
        self.assertIn("Synthetic restored paragraph",delta[self.en_path])
        self.assertIn("French Synthetic restored paragraph",delta[self.fr_path])
        self.assertIn("Joh 1:2",delta[self.fr_path])
        self.assertIn("French Original editor's note.",delta[self.fr_path])
        self.assertEqual(event["receipt"]["kind"],"structural")
        self.assertFalse(event["receipt"]["editorial_approval"])
        self.assertEqual(self.files[self.en_path],self.clean)
        self.files.update(delta)
        # Replaying the structural event must precede duplicate-ID rejection.
        with self.assertRaisesRegex(ValueError,"duplicate correction ID"):
            self.stage([plan])

    def test_reject_undeclared_delta_and_lost_french(self):
        for case in ("delta","mapping","french","evidence","identity"):
            p=self.structural_plan()
            if case=="delta": p["structural_changes"].pop()
            elif case=="mapping": p["node_mapping"][-1]=0
            elif case=="french": p["french_slot_groups"].pop()
            elif case=="evidence": p["evidence"].pop()
            else: p["source_map_after"][0]["attributes"]["n"]="OTHER"
            with self.subTest(case=case),self.assertRaises(ValueError):
                self.stage([p])

    def test_undrafted_structural_revision_does_not_create_target(self):
        p=self.structural_plan()
        p.update(french_draft_exists=False,french_markdown_sha256_before=None,
                 french_slot_groups=None)
        result=plan_structural_correction(self.article,self.clean,None,p)
        self.assertIsNone(result["french_markdown"])
        self.assertIn("Synthetic restored paragraph",result["clean_markdown"])


if __name__=="__main__":
    unittest.main()
