#!/usr/bin/env python3
"""Corpus-wide clean-English vs pinned print OCR triage, not documentary review.

Compare full article Latin-token windows (including multiplicity) against the
candidate page range. Shared page context may inflate recall; no score is
a boundary, a printed-reading attestation, or a correction authorization.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

from scripts.audit_1915_article_ocr_word_counts import bbox_lines, latin_tokens
from scripts.extend_isbe_navigation import OUTPUT as NAV
from scripts.index_isbe_page_navigation import require
from scripts.isbe_pdf_witness import GAP, pinned, save, volume_witness
from scripts.validate_translation_identity import TEI, XML_ID, sha256
from scripts.verify_isbe_correction_repository import verify_repository, revised_xml
from scripts.consolidate_isbe_locators import crosses_gap

OUTPUT=Path("witnesses/print/clean-ocr-triage.json")

def grams(tokens,n):
    return Counter(tuple(tokens[i:i+n]) for i in range(len(tokens)-n+1))

def measure(source,ocr):
    if not source:
        return {"source_words":0,"ocr_context_words":len(ocr),"fourgram_recall":None,
                "status":"empty_latin_body_requires_visual_review"}
    if len(source)<4:
        return {"source_words":len(source),"ocr_context_words":len(ocr),"fourgram_recall":None,
                "status":"short_body_requires_visual_review"}
    src=grams(source,4)
    other=grams(ocr,4)
    total=sum(src.values())
    common=sum((src&other).values())
    recall=common/total
    # Fourgram overlap is sensitive to OCR noise and variant tokenization;
    # rank for inspection only. No high-score article is approved.
    status=("high_context_overlap" if recall>=.95 else
            "intermediate_context_overlap" if recall>=.70 else "low_context_overlap")
    return {"source_words":len(source),"ocr_context_words":len(ocr),
            "source_fourgrams":total,"matching_fourgrams":common,
            "fourgram_recall":round(recall,4),"status":status}

def clean_tokens(article):
    return latin_tokens(" ".join(" ".join(c.itertext()) for c in article
                     if not (c.tag==TEI+"head" and c.get("type")=="index")))

def clean_context(root):
    ctx=verify_repository(root)
    body=revised_xml(ctx).find("./"+TEI+"text/"+TEI+"body")
    return {a.get(XML_ID):a for a in body}

def read_nav(root):
    nav=json.loads((root/NAV).read_text())
    require(nav["schema"]==2 and nav["publication_permitted"] is False,"Invalid navigation")
    return nav

def build(root,volume,output):
    nav=read_nav(root)
    _,manifest=pinned(root)
    pdf=root/"witnesses/print/original"/f"volume-{volume}.pdf"
    witness=volume_witness(manifest,volume,pdf)
    clean=clean_context(root)
    require(set(clean)==set(nav["articles"]),"Clean article inventory mismatch")
    with tempfile.TemporaryDirectory() as tmp:
        bbox=Path(tmp)/"pages.xhtml"
        subprocess.run(["pdftotext","-bbox-layout",str(pdf),str(bbox)],check=True,timeout=300)
        lines=bbox_lines(bbox,witness["pages"])
    pages=defaultdict(list)
    for line in lines:
        pages[line["page"]].extend(latin_tokens(line["text"]))
    rows=[]
    for i,r in nav["articles"].items():
        if r["volume"]!=volume:
            continue
        a=clean[i]
        require(a.get("n")==r["source_key"],"Clean identity mismatch")
        src=clean_tokens(a)
        pair=r["candidate_interval"]
        if pair:
            require(1<=pair[0]<=pair[1]<=witness["pages"] and not crosses_gap(volume,pair,GAP),
                    "Invalid candidate interval")
            ocr=[t for p in range(pair[0],pair[1]+1) for t in pages[p]]
            metrics=measure(src,ocr)
        else:
            metrics={"source_words":len(src),"ocr_context_words":None,"fourgram_recall":None,
                     "status":"unlocated_or_partial_not_scored"}
        rows.append({"article_id":i,"source_key":r["source_key"],"volume":volume,
                     "source_markdown_sha256":sha256(root/"editions/en/classic"/(i+".md")),
                     "candidate_interval":pair,"candidate_method":r["candidate_method"],
                     **metrics,"visual_boundary_verified_by_ocr":False,"documentary_clean_verified":False})
    summary={"volume":volume,"source_pdf_sha256":witness["pdf_sha256"],
             "navigation_sha256":sha256(root/NAV),
             "article_count":len(rows),"status_counts":dict(Counter(r["status"] for r in rows)),
             "publication_permitted":False}
    save(output,{**summary,"articles":rows})
    print(json.dumps(summary))

def merge(root,paths,output):
    nav=read_nav(root)
    _,manifest=pinned(root)
    rows,volumes={},{}
    for path in paths:
        d=json.loads(path.read_text())
        v=d["volume"]
        w,=[w for w in manifest["volumes"] if w["volume"]==v]
        require(v not in volumes and d["source_pdf_sha256"]==w["pdf_sha256"] and
                d["navigation_sha256"]==sha256(root/NAV) and not d["publication_permitted"],
                "Volume pin mismatch")
        for r in d["articles"]:
            i=r["article_id"]
            old=nav["articles"][i]
            require(i not in rows and r["source_key"]==old["source_key"] and
                    v==old["volume"]==r["volume"] and r["candidate_interval"]==old["candidate_interval"] and
                    r["candidate_method"]==old["candidate_method"] and
                    r["source_markdown_sha256"]==sha256(root/"editions/en/classic"/(i+".md")) and
                    not r["visual_boundary_verified_by_ocr"] and not r["documentary_clean_verified"],
                    "Article pin mismatch")
            require(bool(r["candidate_interval"])==(r["status"]!="unlocated_or_partial_not_scored"),
                    "Scoring partial interval forbidden")
            rows[i]=r
        volumes[v]={k:x for k,x in d.items() if k!="articles"}
    require(set(volumes)==set("12345") and set(rows)==set(nav["articles"]),"Incomplete triage")
    ordered=[rows[i] for i in nav["articles"]]
    summary={"schema":1,"navigation_sha256":sha256(root/NAV),
             "article_count":len(ordered),"status_counts":dict(Counter(r["status"] for r in ordered)),
             "documentary_clean_approvals_claimed":0,"publication_permitted":False}
    save(output,{**summary,"volumes":volumes,"articles":ordered})
    print(json.dumps(summary))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    b=sub.add_parser("volume")
    b.add_argument("--volume",choices=list("12345"),required=True)
    b.add_argument("--output",type=Path,required=True)
    m=sub.add_parser("merge")
    m.add_argument("--reports",type=Path,nargs=5,required=True)
    m.add_argument("--output",type=Path,default=OUTPUT)
    a=p.parse_args()
    if a.command=="volume":build(Path("."),a.volume,a.output)
    else:merge(Path("."),a.reports,a.output)

if __name__=="__main__":
    main()
