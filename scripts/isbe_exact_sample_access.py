#!/usr/bin/env python3
"""Read-only research access to the frozen exact-candidate sample.

Render only the sample's existing public-source facsimile context through the
established visual-access log protocol. Never persist raster bytes, change a
manuscript, infer a documentary boundary, or record a comparison outcome.
"""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re

import pymupdf

from scripts.extract_isbe_research_asset import render_page_crop
from scripts.index_isbe_page_navigation import require
from scripts.isbe_clean_ocr_triage import OUTPUT as TRIAGE, NAV
from scripts.isbe_clean_review_queue import OUTPUT as QUEUE, sample_exact
from scripts.isbe_pdf_witness import pinned, volume_witness, GAP
from scripts.consolidate_isbe_locators import crosses_gap
from scripts.validate_translation_identity import sha256


def sample_rows(queue,triage,volume):
    rows={r["article_id"]:r for r in triage["articles"]}
    chosen=sample_exact(triage["articles"],queue["sample_per_volume"])
    ids={r["article_id"] for r in chosen}
    sample=queue["exact_candidate_sample"]
    require(len(sample)==len(ids) and {r["article_id"] for r in sample}==ids,
            "Frozen exact-candidate sample differs")
    result=[]
    for r in sample:
        i=r["article_id"]
        old=rows[i]
        require(re.fullmatch(r"isbe-[a-f0-9]{20}",i) is not None
                and (r["volume"],r["source_key"],r["source_markdown_sha256"])==
                    (old["volume"],old["source_key"],old["source_markdown_sha256"])
                and old["bounded_comparison"]["status"]=="bounded_latin_exact_candidate"
                and r["publication_permitted"] is False,"Sample article pin mismatch")
        if r["volume"]==volume:
            result.append((r,old["bounded_comparison"]))
    return result


def context_boxes(first,next_head,volume,doc):
    """Use a generous OCR-located context, never certify article boundaries."""
    a,b=first["page"],next_head["page"]
    require(type(a) is int and type(b) is int and 1<=a<=b<=len(doc)
            and not crosses_gap(volume,[a,b],GAP),"Invalid sample interval")
    if a==b and first["column"]==next_head["column"] and not doc[a-1].rotation:
        page=doc[a-1]
        height=page.rect.height
        y,z=first["y"],next_head["y"]
        require(first["column"] in ("left","right"),"Invalid column")
        if 0<=y<z<=height:
            x0,x1=(0.0,0.54) if first["column"]=="left" else (0.46,1.0)
            return [(a,[x0,max(0,(y-28)/height),x1,min(1,(z+28)/height)],300)]
    # For a column/page transition, use complete pages. Do not silently
    # truncate a possible crossing of the printed alphabetic section bands.
    return [(p,[0,0,1,1],200) for p in range(a,b+1)]


def emit(kind,unit,index,raw):
    encoded=base64.b64encode(raw).decode("ascii")
    print(f"ISBE_SAMPLE_BEGIN {kind} {unit} {index} {hashlib.sha256(raw).hexdigest()} {len(encoded)}")
    for pos,start in enumerate(range(0,len(encoded),3072)):
        print(f"ISBE_SAMPLE_DATA {kind} {unit} {index} {pos} {encoded[start:start+3072]}")
    print(f"ISBE_SAMPLE_END {kind} {unit} {index}")


def render(root,volume):
    queue=json.loads((root/QUEUE).read_text(encoding="utf-8"))
    triage=json.loads((root/TRIAGE).read_text(encoding="utf-8"))
    require(queue["screening_sha256"]==sha256(root/TRIAGE)
            and queue["navigation_sha256"]==triage["navigation_sha256"]==sha256(root/NAV)
            and not queue["publication_permitted"] and not triage["publication_permitted"],
            "Sample queue or source report drift")
    _,manifest=pinned(root)
    pdf=root/"witnesses/print/original"/f"volume-{volume}.pdf"
    witness=volume_witness(manifest,volume,pdf)
    with pymupdf.open(pdf) as doc:
        for r,bounded in sample_rows(queue,triage,volume):
            i=r["article_id"]
            source=root/"editions/en/classic"/(i+".md")
            require(sha256(source)==r["source_markdown_sha256"],"Sample manuscript changed")
            boxes=context_boxes(bounded["first_line"],bounded["next_heading_line"],volume,doc)
            images=[]
            for index,(p,box,dpi) in enumerate(boxes,1):
                raw,receipt=render_page_crop(doc[p-1],box,dpi)
                images.append({"index":index,"physical_page":p,"bbox":box,**receipt})
                emit("png",i,index,raw)
            receipt={"article_id":i,"source_key":r["source_key"],"volume":volume,
                     "source_markdown_sha256":r["source_markdown_sha256"],
                     "source_pdf_sha256":witness["pdf_sha256"],
                     "screening_sha256":queue["screening_sha256"],
                     "queue_sha256":sha256(root/QUEUE),
                     "first_line":bounded["first_line"],"next_heading_line":bounded["next_heading_line"],
                     "images":images,"boundary_status":"provisional_ocr_context",
                     "documentary_approval":False,"publication_permitted":False}
            emit("receipt",i,0,json.dumps(receipt,sort_keys=True).encode("utf-8"))
            print("ISBE_SAMPLE_RECORD "+json.dumps(receipt,ensure_ascii=False))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--volume",choices=list("12345"),required=True)
    p.add_argument("--root",type=Path,default=Path("."))
    args=p.parse_args()
    render(args.root,args.volume)
