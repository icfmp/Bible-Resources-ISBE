#!/usr/bin/env python3
"""Resolve heading-hinted ISBE entries with local full-body alignment.

Use the existing pinned heading position rather than another global title
search. Only strong ordered body evidence produces a candidate interval.
Every remaining heading hint gets a bounded, explicitly partial review packet.
"""
import argparse
from bisect import bisect_right
from collections import Counter
from difflib import SequenceMatcher
import json
from pathlib import Path
import subprocess
import tempfile

import pymupdf

from scripts.audit_1915_article_ocr_word_counts import bbox_lines, latin_tokens, tei_entries
from scripts.consolidate_isbe_locators import OUTPUT as NAV, consolidate, crosses_gap
from scripts.index_isbe_page_navigation import require
from scripts.isbe_pdf_witness import GAP, copy_and_verify, pinned, save, volume_witness
from scripts.isbe_prose_anchors import INDEX
from scripts.migrate_isbe_manuscripts import ORIGINAL
from scripts.validate_translation_identity import sha256

OUTPUT = Path("witnesses/print/heading-local-review.json")


def verify_navigation(nav, retained):
    # JSON serialization converts observation page tuples to arrays.
    # Compare the exact JSON value, not Python-only container types.
    require(json.loads(json.dumps(nav))==retained,"Consolidated navigation drift")


def load(root):
    nav=consolidate(root)
    verify_navigation(nav,json.loads((root/NAV).read_text()))
    _,manifest=pinned(root)
    old={r["article_id"]:r for r in json.loads((root/INDEX).read_text())["articles"]}
    wanted={r["article_id"]:r for r in nav["unresolved_worklist"] if r["heading_hint_pages"]}
    return nav,manifest,old,wanted


def position_map(lines):
    out={}
    for i,line in enumerate(lines):
        key=(line["page"],line["column"],line["y"])
        if key in out:
            out[key]=None
        else:
            out[key]=i
    return out


def heading_position(row,positions):
    h=row.get("heading_candidate")
    return positions.get((h["page"],h["column"],h["y"])) if h else None


def context_range(volume,page,count):
    first,last=max(1,page-1),min(count,page+1)
    if volume==GAP["volume"]:
        if page<=GAP["before_pdf_page"]:
            last=min(last,GAP["before_pdf_page"])
        else:
            first=max(first,GAP["after_pdf_page"])
    return first,last


def align(source,body):
    n=len(source)
    if n<3:
        return "too_short_or_empty",None
    if n>1800:
        return "long_body_requires_review",None
    if n<=12:
        starts=[i for i in range(min(25,len(body)-n+1)) if body[i:i+n]==source]
        if len(starts)!=1:
            return ("ambiguous_short_body" if starts else "short_body_not_exact"),None
        i=starts[0]
        if n<5 and i>3:
            return "short_body_not_at_heading",None
        return "ordered_exact_short_body",{"first_token":i,"last_token":i+n-1,
                 "source_words":n,"matched_words":n,"source_recall":1.0,"span_precision":1.0}
    matcher=SequenceMatcher(None,source,body,autojunk=False)
    blocks=[b for b in matcher.get_matching_blocks() if b.size>=3]
    if not blocks:
        return "no_ordered_body_blocks",None
    first,last=blocks[0],blocks[-1]
    matched=sum(b.size for b in blocks)
    span=last.b+last.size-first.b
    leading=first.a
    trailing=n-last.a-last.size
    recall=matched/n
    precision=matched/span
    # Demand both ends and the intervening body, not a few isolated phrases.
    edge=min(8,max(2,n//30))
    if (leading>edge or trailing>edge or first.b>24 or recall<0.82
            or precision<0.78 or not 0.8<=span/n<=1.28):
        return "body_alignment_insufficient",None
    return "ordered_local_body_alignment",{
        "first_token":first.b,"last_token":last.b+last.size-1,
        "source_words":n,"matched_words":matched,
        "source_recall":round(recall,4),"span_precision":round(precision,4),
        "unmatched_source_start":leading,"unmatched_source_end":trailing}


def evaluate(entry,lines,start,barriers,count,volume,old):
    if old.get("known_scan_gap_near_extract"):
        return "known_scan_gap",None
    if start is None:
        return "heading_position_unresolved",None
    src=entry["source_latin_tokens"]
    if len(src)>1800:
        return "long_body_requires_review",None
    page=lines[start]["page"]
    j=bisect_right(barriers,start)
    stop=barriers[j] if j<len(barriers) else len(lines)
    body,pages=[],[]
    budget=max(100,int(1.65*len(src))+80)
    for line in lines[start:stop]:
        if line["page"]>page+8 or (volume==GAP["volume"] and
                page<=GAP["before_pdf_page"] and line["page"]>=GAP["after_pdf_page"]):
            break
        tokens=latin_tokens(line["text"])
        body.extend(tokens)
        pages.extend([line["page"]]*len(tokens))
        if len(body)>=budget:
            break
    skip=len(latin_tokens(entry["key"]))
    body,pages=body[skip:budget],pages[skip:budget]
    method,evidence=align(src,body)
    if evidence is None:
        return method,None
    first=max(1,page-1)
    last=min(count,pages[evidence["last_token"]]+1)
    if crosses_gap(volume,[first,last],GAP):
        return "known_scan_gap",None
    return "provisional_heading_local_interval",{
        "first_page":first,"last_page":last,"method":method,
        "heading":{k:lines[start][k] for k in ("page","column","y")},
        "body_evidence":evidence}


def build(root,volume,output):
    nav,manifest,old,wanted=load(root)
    pdf=root/"witnesses/print/original"/f"volume-{volume}.pdf"
    witness=volume_witness(manifest,volume,pdf)
    entries=tei_entries(root/ORIGINAL,volume,manifest)
    rows,verified=[],{}
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp)
        bbox=tmp/"pages.xhtml"
        subprocess.run(["pdftotext","-bbox-layout",str(pdf),str(bbox)],check=True,timeout=300)
        lines=bbox_lines(bbox,witness["pages"])
        positions=position_map(lines)
        # Existing accepted heading coordinates are used as physical barriers,
        # without requiring their alphabetical order or accepting weak OCR heads.
        starts={i:heading_position(r,positions) for i,r in old.items() if r["volume"]==volume}
        barriers=sorted({p for p in starts.values() if p is not None})
        cache={}
        with pymupdf.open(pdf) as doc:
            for e in entries:
                i=e["article_xml_id"]
                if i not in wanted:
                    continue
                hint=wanted[i]
                require(hint["volume"]==volume and hint["source_key"]==e["key"],"Hint identity mismatch")
                status,c=evaluate(e,lines,starts[i],barriers,witness["pages"],volume,old[i])
                # Keep the partial review context distinct from candidate ranges.
                # Preserve all original hint pages including both sides of a gap.
                contexts=sorted({context_range(volume,p,witness["pages"])
                                 for p in hint["heading_hint_pages"]})
                if c:
                    pair=(c["first_page"],c["last_page"])
                    if pair not in verified:
                        dst=tmp/f"p{pair[0]:04d}-{pair[1]:04d}.pdf"
                        copy_and_verify(doc,*pair,dst,cache)
                        verified[pair]={"first_page":pair[0],"last_page":pair[1],
                                        "sha256":sha256(dst),"bytes":dst.stat().st_size}
                        dst.unlink()
                    c["extract_sha256"]=verified[pair]["sha256"]
                rows.append({"article_id":i,"source_key":e["key"],"volume":volume,
                             "source_latin_words":len(e["source_latin_tokens"]),
                             "status":status,"candidate":c,
                             "heading_hint_pages":hint["heading_hint_pages"],
                             "review_context_ranges":[list(p) for p in contexts],
                             "review_context_is_complete_article":False,
                             "visual_boundary_verified":False,"documentary_clean_verified":False})
    summary={"volume":volume,"source_pdf_sha256":witness["pdf_sha256"],
             "navigation_sha256":sha256(root/NAV),
             "status_counts":dict(Counter(r["status"] for r in rows)),
             "hinted_articles":len(rows),"new_candidate_intervals":sum(r["candidate"] is not None for r in rows),
             "publication_permitted":False}
    save(output,{**summary,"verified_research_extracts":list(verified.values()),"articles":rows})
    print(json.dumps(summary))


def merge(root,paths,output):
    nav,manifest,old,wanted=load(root)
    volumes,rows={},{}
    for path in paths:
        d=json.loads(path.read_text())
        v=d["volume"]
        w,=[w for w in manifest["volumes"] if w["volume"]==v]
        require(v not in volumes and d["source_pdf_sha256"]==w["pdf_sha256"] and
                d["navigation_sha256"]==sha256(root/NAV) and not d["publication_permitted"],
                "Volume pin mismatch")
        rec={(r["first_page"],r["last_page"]):r["sha256"] for r in d["verified_research_extracts"]}
        for row in d["articles"]:
            i=row["article_id"]
            hint=wanted[i]
            require(i not in rows and row["source_key"]==hint["source_key"] and
                    v==hint["volume"]==row["volume"] and
                    row["heading_hint_pages"]==hint["heading_hint_pages"] and
                    not any(row[k] for k in ("visual_boundary_verified","documentary_clean_verified",
                                             "review_context_is_complete_article")),"Hint identity/evidence mismatch")
            expected=sorted({context_range(v,p,w["pages"]) for p in hint["heading_hint_pages"]})
            require(row["review_context_ranges"]==[list(p) for p in expected],"Review context drift")
            c=row["candidate"]
            if c:
                pair=(c["first_page"],c["last_page"])
                require(not old[i]["known_scan_gap_near_extract"] and not crosses_gap(v,pair,GAP)
                        and 1<=pair[0]<=pair[1]<=w["pages"] and
                        rec.get(pair)==c["extract_sha256"],"Invalid candidate receipt")
            rows[i]=row
        volumes[v]={k:x for k,x in d.items() if k!="articles"}
    require(set(volumes)==set("12345") and set(rows)==set(wanted),"Incomplete hinted inventory")
    ordered=[rows[i] for i in wanted]
    new=sum(r["candidate"] is not None for r in ordered)
    remaining=[r for r in ordered if not r["candidate"]]
    groups={}
    for row in remaining:
        for first,last in row["review_context_ranges"]:
            k=f'v{row["volume"]}-p{first:04d}-{last:04d}'
            groups.setdefault(k,{"volume":row["volume"],"first_page":first,"last_page":last,
                                  "article_ids":[]})["article_ids"].append(row["article_id"])
    summary={"schema":1,"navigation_sha256":sha256(root/NAV),
             "hinted_articles":len(ordered),"new_candidate_intervals":new,
             "combined_candidate_intervals":nav["summary"]["candidate_intervals"]+new,
             "remaining_hinted":len(remaining),"remaining_total":len(nav["unresolved_worklist"])-new,
             "review_context_groups":len(groups),"status_counts":dict(Counter(r["status"] for r in ordered)),
             "publication_permitted":False}
    save(output,{**summary,"volumes":volumes,"articles":ordered,"partial_review_groups":groups})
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
