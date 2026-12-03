#!/usr/bin/env python3
"""Bind a synthetic revised TEI profile to the existing pinned official schemas."""
import argparse
import json
from pathlib import Path

from scripts.validate_translation_identity import sha256
from scripts.prepare_isbe_clean_correction import require

BASE = Path("workspace/changes/tei-p5-candidate-v1.json")


def prepare(directory, base=BASE):
    directory=Path(directory)
    candidate=directory/"candidate.xml"
    pilot=json.loads((directory/"pilot.json").read_text(encoding="utf-8"))
    profile=json.loads((directory/"profile.json").read_text(encoding="utf-8"))
    pin=sha256(candidate)
    require(pilot["candidate_sha256"]==profile["source_xml_sha256"]==pin,
            "Candidate/profile/pilot digest mismatch")
    require(pilot["publication_permitted"] is False and pilot["editorial_approval"] is False
            and pilot["candidate_articles"]==profile["entry_count"]
            and profile["profile_status"]=="candidate_subset_conformant"
            and not profile["profile_rule_findings"] and not profile["duplicate_xml_ids"]
            and not profile["link_classes"].get("active_original_isbe_target",0),
            "Revised candidate profile failed")
    manifest={"official_tei_p5":json.loads(Path(base).read_text(encoding="utf-8"))["official_tei_p5"],
              "expected_candidate_sha256":pin}
    technical={"kind":"revised_candidate_technical_profile","candidate_sha256":pin,
               "serialized_profile_check":"PASS","article_parity":"NOT_ASSERTED",
               "editorial_approval":False,"publication_permitted":False}
    for name,value in (("schema-manifest.json",manifest),("schema-profile.json",technical)):
        with (directory/name).open("x",encoding="utf-8") as out:
            json.dump(value,out,indent=2)
            out.write("\n")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--directory",type=Path,required=True)
    prepare(p.parse_args().directory)
