#!/usr/bin/env python3
"""Paired OCR qualification on existing attested correction regions.

Never change a manuscript or retain OCR prose. Both engines use identical
historical crops and the same literal control groups as the embedded layer.
"""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

from scripts.extract_isbe_research_asset import render_page_crop
from scripts.index_isbe_page_navigation import require
from scripts.isbe_clean_ocr_triage import OUTPUT as TRIAGE, literal_control_rows
from scripts.isbe_pdf_witness import pinned, save, volume_witness
from scripts.validate_translation_identity import sha256
from scripts.verify_isbe_correction_repository import verify_repository

# Recomputable diagnostics are temporary; never retain them with manuscripts.
OUTPUT=Path("workspace/tmp/ocr-triage/clean-reocr-qualification.json")
LANGUAGES=("eng","eng+grc+heb+ara")
DPI=300
PSM=6


def identity(row):
    return {k:v for k,v in row.items() if k not in ("status","region_matches")}


def paired_rows(baseline, candidate):
    require(len(baseline)==len(candidate),"OCR control count drift")
    rows=[]
    for old,new in zip(baseline,candidate,strict=True):
        require(identity(old)==identity(new),"OCR control identity drift")
        rows.append({**identity(old),"embedded_status":old["status"],
                     "reocr_status":new["status"],
                     "reocr_region_matches":new.get("region_matches")})
    return rows


def summary(rows):
    return {"status_counts":dict(Counter(r["reocr_status"] for r in rows)),
            "transitions":[{"embedded":a,"reocr":b,"count":n}
                           for (a,b),n in sorted(Counter(
                               (r["embedded_status"],r["reocr_status"]) for r in rows).items())],
            "controls":len(rows)}


def engine_receipt():
    version=subprocess.run(["tesseract","--version"],check=True,capture_output=True,text=True,timeout=15)
    langs=subprocess.run(["tesseract","--list-langs"],check=True,capture_output=True,text=True,timeout=15)
    lines=langs.stdout.splitlines()
    match=re.search(r'"([^"]+)"',lines[0])
    require(match is not None,"Cannot locate Tesseract data directory")
    folder=Path(match.group(1))
    names=sorted({x for lang in LANGUAGES for x in lang.split("+")})
    require(set(names)<=set(lines[1:]),"Required OCR language data missing")
    return folder,{"version":version.stdout.splitlines()[0],
                   "traineddata_sha256":{n:sha256(folder/(n+".traineddata")) for n in names},
                   "dpi":DPI,"psm":PSM,"threads":1}


class RasterReader:
    def __init__(self, folder, languages):
        self.folder=folder
        self.languages=languages
        self.cache={}
        self.receipts={}

    def __call__(self,page,bbox):
        raw,receipt=render_page_crop(page,bbox,DPI)
        key=receipt["png_sha256"]
        if key not in self.cache:
            result=subprocess.run(["tesseract","stdin","stdout","--tessdata-dir",
                                   str(self.folder),"-l",self.languages,"--psm",str(PSM)],
                                  input=raw,capture_output=True,check=True,timeout=90,
                                  env={**os.environ,"OMP_THREAD_LIMIT":"1"})
            text=result.stdout.decode("utf-8")
            self.cache[key]=text
            self.receipts[key]={"png_sha256":key,
                                "ocr_utf8_sha256":hashlib.sha256(result.stdout).hexdigest(),
                                "width":receipt["width"],"height":receipt["height"]}
        return self.cache[key]


def build(root,output):
    ctx=verify_repository(root)
    _,manifest=pinned(root)
    retained=json.loads((root/TRIAGE).read_text(encoding="utf-8"))
    require(retained["publication_permitted"] is False,"Unexpected publication flag")
    baseline=retained["literal_control_rows"]
    require(len(baseline)==retained["literal_control_groups"],"Baseline control inventory drift")
    by_volume={}
    for v in "12345":
        pdf=root/"witnesses/print/original"/f"volume-{v}.pdf"
        volume_witness(manifest,v,pdf)
        by_volume[v]=(pdf,literal_control_rows(ctx,v,pdf))
    require([r for v in "12345" for r in by_volume[v][1]]==baseline,
            "Embedded control report does not replay")
    folder,engine=engine_receipt()
    modes={}
    for lang in LANGUAGES:
        reader=RasterReader(folder,lang)
        compared=[]
        for v in "12345":
            pdf,old=by_volume[v]
            compared.extend(paired_rows(old,literal_control_rows(ctx,v,pdf,reader)))
        modes[lang]={**summary(compared),"unique_raster_regions":len(reader.receipts),
                     "region_receipts":list(reader.receipts.values()),"rows":compared}
    report={"schema":1,"scope":"Paired local pattern recognition; no documentary approval or individual defect recall",
            "embedded_report_sha256":sha256(root/TRIAGE),"engine":engine,
            "baseline_counts":retained["literal_control_counts"],
            "control_groups":len(baseline),"modes":modes,"publication_permitted":False}
    save(output,report)
    print(json.dumps({k:v for k,v in report.items() if k!="modes"}))
    for lang,mode in modes.items():
        print(json.dumps({"languages":lang,**{k:v for k,v in mode.items()
                                             if k not in ("rows","region_receipts")}}))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path("."))
    parser.add_argument("--output",type=Path,default=OUTPUT)
    args=parser.parse_args()
    build(args.root,args.output)


if __name__=="__main__":
    main()
