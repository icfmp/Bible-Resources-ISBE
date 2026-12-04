"""Materialize article-region packets from the independently pinned missing folios.

Research locators are kept separate from Cornell observations. A packet is
not an approved correction, nor a complete cross-witness article.
"""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import textwrap
import pymupdf
from scripts.extract_isbe_research_asset import render_page_crop
from scripts.index_isbe_page_navigation import build, require
from scripts.validate_translation_identity import sha256

def emit(kind,unit,index,raw):
    encoded=base64.b64encode(raw).decode("ascii")
    print(f"ISBE_PACKET_BEGIN {kind} {unit} {index} {hashlib.sha256(raw).hexdigest()} {len(encoded)}")
    for j,chunk in enumerate(textwrap.wrap(encoded,3072)):
        print(f"ISBE_PACKET_DATA {kind} {unit} {index} {j} {chunk}")
    print(f"ISBE_PACKET_END {kind} {unit} {index}",flush=True)

def prepare(root,folder,regions,witness):
    nav=build(root)
    require(regions["schema"]==1 and regions["source_sha256"]==witness["sha256"]
            and not regions["publication_permitted"],"Supplemental pin mismatch")
    extract=folder/"folios-2887-2888.pdf"
    extraction=json.loads((folder/"extraction-receipt.json").read_text())
    require(extraction["alternate_source_sha256"]==witness["sha256"] and
            extraction["geometry_raster_text_verified"] and
            extraction["extract_sha256"]==sha256(extract),"Supplemental extract receipt mismatch")
    expected={r["physical_page"]:r for r in witness["rendered_pages"]}
    records=[]
    seen=set()
    with pymupdf.open(extract) as doc:
        require(len(doc)==2,"Supplemental extract page count mismatch")
        for p in regions["pages"]:
            n=p["physical_page"]
            require(n in (77,78) and p["printed_folio"]==n+2810 and
                    p["preview_sha256"]==expected[n]["preview_sha256"],"Supplemental page pin mismatch")
            require(n not in seen,"Duplicate supplemental page")
            seen.add(n)
            for i,g in enumerate(p["regions"]):
                unit=g["article_id"]
                a=nav["articles"][unit]
                require(a["source_key"]==g["source_key"] and a["volume"]=="5","Article identity mismatch")
                x1,y1,x2,y2=g["bbox"]
                box=[max(0,x1-.015),max(0,y1-.025),min(1,x2+.015),min(1,y2+.025)]
                raw,render=render_page_crop(doc[n-77],box,dpi=300)
                md=(root/"editions/en/classic"/(unit+".md")).read_bytes()
                record={"article_id":unit,"source_key":g["source_key"],"physical_page":n,
                        "printed_folio":p["printed_folio"],"source_pdf_sha256":witness["sha256"],
                        "page_preview_sha256":p["preview_sha256"],"region_index":i,"bbox":g["bbox"],
                        "starts":g["starts"],"ends":g["ends"],"render":render,
                        "source_markdown_sha256":hashlib.sha256(md).hexdigest(),
                        "documentary_clean_verified":False}
                records.append(record)
                # Emit full source only for the eight complete within-page entries.
                if g["starts"] and g["ends"]:
                    emit("receipt",unit,0,json.dumps(record,ensure_ascii=False).encode())
                    emit("markdown",unit,0,md)
                    emit("png",unit,1,raw)
    require(seen=={77,78},"Missing supplemental pages")
    report={"scope":"Supplemental research regions, not documentary approval",
            "source_pdf_sha256":witness["sha256"],"records":records,
            "complete_within_page_packets":sum(r["starts"] and r["ends"] for r in records),
            "publication_permitted":False}
    (folder/"supplemental-region-receipt.json").write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n")
    print(json.dumps({k:v for k,v in report.items() if k!="records"}))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--folder",type=Path,required=True)
    p.add_argument("--regions",type=Path,required=True)
    p.add_argument("--witness",type=Path,required=True)
    a=p.parse_args()
    prepare(Path("."),a.folder,json.loads(a.regions.read_text()),json.loads(a.witness.read_text()))

if __name__=="__main__":
    main()
