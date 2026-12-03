#!/usr/bin/env python3
"""Second independent structural pass for unresolved ISBE research locators.

Borrow MHCC's heading/structure corroboration, using physical print order
instead of assuming canonical dictionary order. Keep all earlier evidence.
This is navigation only, not text or boundary certification.
"""
import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
import json
from pathlib import Path
import subprocess
import tempfile

import pymupdf

from scripts.audit_1915_article_ocr_word_counts import (
    bbox_lines, latin_tokens, tei_entries, token_fourgram_overlap,
)
from scripts.research_1915_print_pages import candidate_heading, normalize
from scripts.isbe_pdf_witness import GAP, copy_and_verify, pinned, save, volume_witness
from scripts.isbe_prose_anchors import INDEX, REPORT
from scripts.migrate_isbe_manuscripts import ORIGINAL
from scripts.validate_translation_identity import sha256

OUTPUT = Path("witnesses/print/structural-anchor-candidates.json")


def heading_positions(entries, lines):
    by_first = defaultdict(list)
    for e in entries:
        name = normalize(e["key"])
        if name:
            by_first[name.split()[0]].append((name, e))
    hits = defaultdict(list)
    all_positions = []
    for i, line in enumerate(lines):
        text = line["text"]
        cleaned = normalize(text)
        if not cleaned:
            continue
        candidates = [(len(name), e) for name,e in by_first.get(cleaned.split()[0], [])
                      if candidate_heading(text,e["key"]) >= 4]
        if not candidates:
            continue
        longest=max(n for n,e in candidates)
        winners=[e for n,e in candidates if n==longest]
        # An ambiguous head is still a potential physical boundary.
        all_positions.append(i)
        if len(winners)==1:
            hits[winners[0]["article_xml_id"]].append(i)
    return hits, all_positions


def find_exact(haystack, needle, limit):
    if not needle:
        return []
    return [i for i in range(min(limit+1,len(haystack)-len(needle)+1))
            if haystack[i:i+len(needle)]==needle]


def locate(entry, lines, hits, barriers, count, volume, previous):
    ident=entry["article_xml_id"]
    tokens=entry["source_latin_tokens"]
    keylen=len(latin_tokens(entry["key"]))
    old=previous.get("heading_candidate")
    matches=[]
    for i in hits:
        start=lines[i]
        if old and (start["page"]!=old["page"] or start["column"]!=old["column"]
                    or abs(start["y"]-old["y"])>1):
            continue
        j=bisect_right(barriers,i)
        stop=barriers[j] if j<len(barriers) else len(lines)
        # Bound local work; never match through another plausible printed head.
        body=[]
        pages=[]
        budget=max(100,2*len(tokens)+70)
        for line in lines[i:stop]:
            ts=latin_tokens(line["text"])
            body.extend(ts)
            pages.extend([line["page"]]*len(ts))
            if len(body)>budget:
                break
        body,pages=body[keylen:],pages[keylen:]
        if not tokens or not body:
            continue
        end=None
        method=None
        evidence={}
        if len(tokens)<=80:
            exact=find_exact(body,tokens,24 if len(tokens)>=4 else 0)
            if len(exact)==1:
                end=pages[exact[0]+len(tokens)-1]
                method="exact_short_body_after_heading"
                evidence={"source_words":len(tokens),"words_before_match":exact[0]}
        elif stop<len(lines) and len(body)<=budget:
            recall,precision=token_fourgram_overlap(tokens,body)
            ratio=len(body)/len(tokens)
            if recall is not None and recall>=0.65 and precision>=0.60 and 0.70<=ratio<=1.60:
                end=lines[stop]["page"]
                method="physical_next_heading_and_prose_overlap"
                evidence={"source_words":len(tokens),"ocr_words":len(body),
                          "fourgram_recall":recall,"fourgram_precision":precision}
        if end is None:
            continue
        first=max(1,start["page"]-1)
        last=min(count,end+1)
        if volume==GAP["volume"] and first<=GAP["before_pdf_page"] and last>=GAP["after_pdf_page"]:
            continue
        matches.append({"first_page":first,"last_page":last,"method":method,
                        "heading":{"page":start["page"],"column":start["column"],"y":start["y"]},
                        **evidence})
    if len(matches)==1:
        return "provisional_structural_interval",matches[0]
    return ("ambiguous" if matches else "unresolved"),None


def load(root):
    ids,manifest=pinned(root)
    baseline=json.loads((root/INDEX).read_text())
    prose=json.loads((root/REPORT).read_text())
    old={r["article_id"]:r for r in baseline["articles"]}
    extra={r["article_id"]:r for r in prose["articles"]}
    if (prose["baseline_index_sha256"]!=sha256(root/INDEX) or
        set(old)!=set(extra) or set(old)!={i for i,k in ids}):
        raise ValueError("Earlier index/report identity drift")
    return ids,manifest,old,extra


def prior(old,extra):
    if (old.get("extract") or {}).get("whole_article_candidate"):
        return "heading_index"
    if "extract_sha256" in (extra.get("candidate") or {}):
        return "prose_anchor"
    return None


def build(root,volume,output):
    _,manifest,old,extra=load(root)
    pdf=root/"witnesses/print/original"/f"volume-{volume}.pdf"
    witness=volume_witness(manifest,volume,pdf)
    entries=tei_entries(root/ORIGINAL,volume,manifest)
    with tempfile.TemporaryDirectory() as work:
        work=Path(work)
        bbox=work/"pages.xhtml"
        subprocess.run(["pdftotext","-bbox-layout",str(pdf),str(bbox)],check=True,timeout=300)
        lines=bbox_lines(bbox,witness["pages"])
        hits,barriers=heading_positions(entries,lines)
        rows=[]
        receipts,cache={},{}
        with pymupdf.open(pdf) as source:
            for e in entries:
                ident=e["article_xml_id"]
                method=prior(old[ident],extra[ident])
                if method:
                    status,candidate="already_located",None
                else:
                    status,candidate=locate(e,lines,hits.get(ident,[]),barriers,
                                            witness["pages"],volume,old[ident])
                if candidate:
                    pair=(candidate["first_page"],candidate["last_page"])
                    if pair not in receipts:
                        dst=work/f"p{pair[0]:04d}-{pair[1]:04d}.pdf"
                        copy_and_verify(source,*pair,dst,cache)
                        receipts[pair]={"first_page":pair[0],"last_page":pair[1],
                                        "sha256":sha256(dst),"bytes":dst.stat().st_size}
                        dst.unlink()
                    candidate["extract_sha256"]=receipts[pair]["sha256"]
                rows.append({"article_id":ident,"source_key":e["key"],"volume":volume,
                             "prior_method":method,"status":status,"candidate":candidate,
                             "visual_boundary_verified":False,"documentary_clean_verified":False})
    summary={"volume":volume,"source_pdf_sha256":witness["pdf_sha256"],
             "baseline_index_sha256":sha256(root/INDEX),"prose_report_sha256":sha256(root/REPORT),
             "status_counts":dict(Counter(r["status"] for r in rows)),
             "additional_intervals":sum(r["candidate"] is not None for r in rows),
             "publication_permitted":False}
    save(output,{**summary,"verified_research_extracts":list(receipts.values()),"articles":rows})
    print(json.dumps(summary))


def merge(root,paths,output):
    ids,manifest,old,extra=load(root)
    volumes,rows={},{}
    for path in paths:
        d=json.loads(path.read_text())
        v=d["volume"]
        w,=[w for w in manifest["volumes"] if w["volume"]==v]
        if (v in volumes or d["source_pdf_sha256"]!=w["pdf_sha256"]
            or d["baseline_index_sha256"]!=sha256(root/INDEX)
            or d["prose_report_sha256"]!=sha256(root/REPORT) or d["publication_permitted"]):
            raise ValueError("Report pin mismatch")
        rec={(r["first_page"],r["last_page"]):r["sha256"]
             for r in d["verified_research_extracts"]}
        for row in d["articles"]:
            i=row["article_id"]
            if (i in rows or old[i]["source_key"]!=row["source_key"] or old[i]["volume"]!=v
                or row["prior_method"]!=prior(old[i],extra[i]) or row["visual_boundary_verified"]
                or row["documentary_clean_verified"]):
                raise ValueError("Identity/evidence mismatch")
            c=row["candidate"]
            if c:
                pair=(c["first_page"],c["last_page"])
                if (row["prior_method"] or not 1<=pair[0]<=pair[1]<=w["pages"]
                    or pair not in rec or rec[pair]!=c["extract_sha256"]):
                    raise ValueError("Unverified or duplicate supplemental interval")
            rows[i]=row
        volumes[v]={k:x for k,x in d.items() if k!="articles"}
    if set(volumes)!=set("12345") or set(rows)!={i for i,k in ids}:
        raise ValueError("Incomplete corpus")
    ordered=[rows[i] for i,k in ids]
    counts=Counter(r["prior_method"] or ("structural_anchor" if r["candidate"] else "unresolved") for r in ordered)
    summary={"schema":1,"article_count":len(ordered),
             "baseline_index_sha256":sha256(root/INDEX),"prose_report_sha256":sha256(root/REPORT),
             "coverage":dict(counts),"provisional_intervals":len(ordered)-counts["unresolved"],
             "publication_permitted":False}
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
