#!/usr/bin/env python3
"""Extract research-only illustration crops from verified original facsimiles.

No enhancement, OCR, reconstruction, publication or implicit identification.
The crop is a rendered witness derivative, not an original embedded image.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re

import pymupdf

from scripts.index_isbe_page_navigation import build, require
from scripts.stage_isbe_correction_revisions import observation_digest
from scripts.validate_isbe_documentary_pages import LEDGER,load_ledger,summarize
from scripts.validate_translation_identity import sha256

ORIGINAL = Path("witnesses/print/original")
KINDS = {"illustration","map","plate","table","diagram"}


def render_page_crop(source, bbox, dpi=300):
    """Render a normalized displayed-page region from an already opened witness."""
    require(type(dpi) is int and 72<=dpi<=600,"Research render DPI outside supported bounds")
    require(isinstance(bbox,list) and len(bbox)==4 and
            all(type(n) in (int,float) and 0<=n<=1 for n in bbox) and
            bbox[0]<bbox[2] and bbox[1]<bbox[3],"Invalid normalized crop")
    rect=source.rect
    clip=pymupdf.Rect(rect.x0+bbox[0]*rect.width,rect.y0+bbox[1]*rect.height,
                      rect.x0+bbox[2]*rect.width,rect.y0+bbox[3]*rect.height)
    pix=source.get_pixmap(dpi=dpi,clip=clip,colorspace=pymupdf.csRGB,alpha=False)
    require(pix.width>0 and pix.height>0,"Empty rendered research crop")
    raw=pix.tobytes("png")
    return raw,{"width":pix.width,"height":pix.height,"dpi":dpi,
                "page_rotation":source.rotation,"page_rect":list(rect),
                "clip_rect":list(clip),
                "pixel_sha256":hashlib.sha256(pix.samples).hexdigest(),
                "png_sha256":hashlib.sha256(raw).hexdigest()}


def render_crop(pdf, expected_sha, page, bbox, dpi=300):
    require(sha256(pdf)==expected_sha,"Original witness SHA-256 mismatch")
    with pymupdf.open(pdf) as doc:
        require(type(page) is int and 1<=page<=len(doc),"Physical page outside witness")
        return render_page_crop(doc[page-1],bbox,dpi)


def prepare_asset(root,nav,observations,request,dpi=300):
    summarize(nav,observations)
    latest={(r["volume"],r["page"]):r for r in observations}
    row=next((r for r in latest.values() if r["observation_id"]==request["observation_id"]),None)
    require(row is not None and request["observation_sha256"]==observation_digest(row),
            "Unknown, stale or altered illustration observation")
    require(isinstance(request["asset_id"],str) and
            re.fullmatch(r"[a-z0-9][a-z0-9._-]*",request["asset_id"]) and
            request["kind"] in KINDS,"Invalid illustration ID or kind")
    i=request["region_index"]
    require(type(i) is int and 0<=i<len(row["regions"]),"Invalid illustration region")
    region=row["regions"][i]
    require(region["kind"]!="unresolved" and request["unit_id"]==region["unit_id"],
            "Illustration not bound to a classified documentary unit")
    box=request["bbox"]
    parent=region["bbox"]
    require(isinstance(box,list) and len(box)==4 and
            all(type(n) in (int,float) and 0<=n<=1 for n in box) and
            parent[0]<=box[0]<box[2]<=parent[2] and
            parent[1]<=box[1]<box[3]<=parent[3],
            "Illustration crop must be inside observed region")
    require(isinstance(request["notes"],str) and request["notes"].strip() and
            request["caption_status"] in ("included","separate","none_observed","uncertain"),
            "Explicit crop notes and caption status required")
    volume=row["volume"]
    require(volume in nav["volumes"] and re.fullmatch(r"[0-9]+",volume),"Invalid witness volume")
    pdf=Path(root)/ORIGINAL/f"volume-{volume}.pdf"
    raw,render=render_crop(pdf,row["original_sha256"],row["page"],box,dpi)
    receipt={"schema":1,"asset_id":request["asset_id"],"kind":request["kind"],
             "unit_id":region["unit_id"],"source_sha256":nav["source_sha256"],
             "observation_id":row["observation_id"],"observation_sha256":observation_digest(row),
             "volume":volume,"physical_page":row["page"],"printed_folio":row["printed_folio"],
             "original_pdf":str(pdf.relative_to(root)),"original_sha256":row["original_sha256"],
             "verified_page_locator":row["locator"],"region_index":i,"bbox":box,
             "caption_status":request["caption_status"],"notes":request["notes"],
             "render":render,"renderer":"PyMuPDF "+pymupdf.VersionBind,
             "enhancement_applied":False,"documentary_approval":False,
             "redistribution_status":"research_only_not_cleared","publication_permitted":False}
    return raw,receipt


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path("."))
    parser.add_argument("--request",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True,
                        help="New research directory outside the repository")
    parser.add_argument("--dpi",type=int,default=300)
    args=parser.parse_args()
    root=args.root.resolve()
    out=args.output.resolve()
    require(not out.is_relative_to(root),"Research crops must stay outside repository")
    nav=build(root)
    load_ledger(root)
    _,*observations=[json.loads(line) for line in (root/LEDGER).read_text(encoding="utf-8").splitlines()]
    raw,receipt=prepare_asset(root,nav,observations,json.loads(args.request.read_text(encoding="utf-8")),args.dpi)
    out.mkdir(parents=True,exist_ok=False)
    (out/"crop.png").write_bytes(raw)
    (out/"receipt.json").write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(receipt,ensure_ascii=False))


if __name__=="__main__":
    main()
