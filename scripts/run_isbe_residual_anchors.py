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

OUTPUT = Path("witnesses/print/residual-anchor-candidates.json")


from scripts.isbe_residual_anchors import prepare, evaluate, STRUCTURAL
from scripts.isbe_structural_anchors import prior as prior_structural

def load(root):
    ids,manifest=pinned(root)
    baseline=json.loads((root/INDEX).read_text())
    prose=json.loads((root/REPORT).read_text())
    old={r["article_id"]:r for r in baseline["articles"]}
    extra={r["article_id"]:r for r in prose["articles"]}
    if (prose["baseline_index_sha256"]!=sha256(root/INDEX) or
        set(old)!=set(extra) or set(old)!={i for i,k in ids}):
        raise ValueError("Earlier index/report identity drift")
    struct=json.loads((root/STRUCTURAL).read_text())
    rows={r["article_id"]:r for r in struct["articles"]}
    if (set(rows)!=set(old) or struct["baseline_index_sha256"]!=sha256(root/INDEX)
        or struct["prose_report_sha256"]!=sha256(root/REPORT)):
        raise ValueError("Structural report mismatch")
    for ident,row in rows.items():
        if row["prior_method"]!=prior_structural(old[ident],extra[ident]):
            raise ValueError("Structural report prior evidence mismatch")
    return ids,manifest,old,rows


def prior(old,extra):
    return extra["prior_method"] or ("structural_anchor" if extra["candidate"] else None)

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
        hits,barriers=prepare(entries,lines,old,extra)
        rows=[]
        receipts,cache={},{}
        with pymupdf.open(pdf) as source:
            for e in entries:
                ident=e["article_xml_id"]
                method=prior(old[ident],extra[ident])
                if method:
                    status,candidate="already_located",None
                else:
                    status,candidate=evaluate(e,lines,hits.get(ident,[]),barriers,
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
             "baseline_index_sha256":sha256(root/INDEX),"structural_report_sha256":sha256(root/STRUCTURAL),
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
            or d["structural_report_sha256"]!=sha256(root/STRUCTURAL) or d["publication_permitted"]):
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
    counts=Counter(r["prior_method"] or ("residual_anchor" if r["candidate"] else "unresolved") for r in ordered)
    summary={"schema":1,"article_count":len(ordered),
             "baseline_index_sha256":sha256(root/INDEX),"structural_report_sha256":sha256(root/STRUCTURAL),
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
