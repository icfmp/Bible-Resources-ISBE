#!/usr/bin/env python3
"""Supplemental MHC-style prose anchors for ISBE facsimiles (#163).

Never replace existing heading/visual ledgers. Latin OCR anchors only locate
candidate research pages; they cannot certify boundaries, typography or text.
Adapted from MHC scripts/locate_historical_chapters.py, with ISBE column order.
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import subprocess
import tempfile

import pymupdf

from scripts.audit_1915_article_ocr_word_counts import bbox_lines, latin_tokens, tei_entries
from scripts.isbe_pdf_witness import GAP, MANIFEST, copy_and_verify, pinned, save, volume_witness
from scripts.migrate_isbe_manuscripts import ORIGINAL
from scripts.validate_translation_identity import sha256

N = 7
WINDOW = 260
EDGE = 50
INDEX = Path("witnesses/print/index.json")
REPORT = Path("witnesses/print/prose-anchor-candidates.json")


def grams(tokens, offsets):
    for i in offsets:
        yield i, tuple(tokens[i:i+N])


def anchor_candidates(entries, lines):
    # Index both ends using absolute source offsets. Overlapping windows
    # (short articles) must not be mistaken for duplicate source occurrences.
    lookup = {}
    repeated = set()
    for entry in entries:
        ident = entry["article_xml_id"]
        tokens = entry["source_latin_tokens"]
        last = max(0, len(tokens)-N+1)
        offsets = sorted(set(range(min(last, WINDOW-N+1))) |
                         set(range(max(0,len(tokens)-WINDOW), last)))
        for pos, gram in grams(tokens, offsets):
            if gram in lookup:
                repeated.add(gram)
            else:
                lookup[gram] = (ident, pos)
    for gram in repeated:
        lookup.pop(gram, None)
    # Stream across lines and columns in the existing guarded reading order.
    # A hit spanning a page boundary remains anchored to both physical pages.
    ocr, loc = [], []
    for line in lines:
        tokens = latin_tokens(line["text"])
        ocr.extend(tokens)
        loc.extend([line["page"]]*len(tokens))
    found, duplicates = {}, set()
    for i, gram in grams(ocr, range(max(0,len(ocr)-N+1))):
        if gram not in lookup:
            continue
        if gram in found:
            duplicates.add(gram)
        else:
            found[gram] = i
    hits = defaultdict(list)
    for gram, p in found.items():
        if gram not in duplicates:
            ident, pos = lookup[gram]
            hits[ident].append((pos, p, loc[p], loc[p+N-1]))
    return hits


def choose(hits, size, side):
    # Require three independent ordered 7-grams in a compact alignment.
    # A different plausible alignment anywhere else is left unresolved.
    window = [h for h in hits if (h[0] < WINDOW-N+1 if side == "start"
                                 else h[0] >= max(0,size-WINDOW))]
    window.sort(key=lambda h:(h[1],h[0]))
    candidates = []
    for base in window:
        aligned = [h for h in window if abs((h[1]-h[0])-(base[1]-base[0])) <= 35]
        chosen = []
        for h in aligned:
            if not chosen or (h[0]>=chosen[-1][0]+N and h[1]>=chosen[-1][1]+N):
                chosen.append(h)
        if len(chosen)<3:
            continue
        edge = chosen[0] if side=="start" else chosen[-1]
        unmatched = edge[0] if side=="start" else size-edge[0]-N
        if unmatched > EDGE:
            continue
        candidates.append((len(chosen),unmatched,edge,chosen))
    if not candidates:
        return {"status":"unlocated"}
    candidates.sort(key=lambda c:(-c[0],c[1],c[2][1]))
    best = candidates[0]
    if any(abs(c[2][1]-best[2][1])>WINDOW and c[0]>=best[0]*0.7
           for c in candidates[1:]):
        return {"status":"ambiguous"}
    score, unmatched, edge, _ = best
    return {"status":"located","page":edge[2] if side=="start" else edge[3],
            "ocr_token":edge[1], "source_token":edge[0],
            "independent_exact_7grams":score,"unmatched_edge_words":unmatched}


def propose(entry, hits, previous, count, volume):
    ident = entry["article_xml_id"]
    size = len(entry["source_latin_tokens"])
    a,b = choose(hits,size,"start"),choose(hits,size,"end")
    row = {"article_id":ident,"source_key":entry["key"],"volume":volume,
           "baseline_status":previous["status"],"start_anchor":a,"end_anchor":b,
           "candidate":None,"status":"unresolved","visual_boundary_verified":False,
           "documentary_clean_verified":False}
    if size < 3*N:
        row["status"]="short_article_requires_other_evidence"
        return row
    if a["status"]!="located" or b["status"]!="located":
        return row
    if a["ocr_token"]>b["ocr_token"] or a["source_token"]>b["source_token"]:
        row["status"]="anchor_order_conflict"
        return row
    # Allow whole neighboring pages for context; not exact article bounds.
    # Even an exact first body word may follow a heading on the prior page.
    first,last=max(1,a["page"]-1),min(count,b["page"]+1)
    if first>last or (volume==GAP["volume"] and
                      first<=GAP["before_pdf_page"] and last>=GAP["after_pdf_page"]):
        row["status"]="scan_gap_or_order_conflict"
        return row
    # Prevent very long unrelated spans with no interior evidence.
    interior = [h for h in hits if a["ocr_token"]<=h[1]<=b["ocr_token"]]
    if not interior or b["ocr_token"]-a["ocr_token"]>max(4*size,size+500):
        row["status"]="implausible_span"
        return row
    old=previous.get("extract")
    if old and not first<=old["first_page"]<=last:
        row["status"]="heading_conflict"
        return row
    row.update(status="provisional_prose_interval",
               candidate={"first_page":first,"last_page":last})
    return row


def build(root, volume, output):
    _, manifest=pinned(root)
    pdf=root/"witnesses/print/original"/f"volume-{volume}.pdf"
    witness=volume_witness(manifest,volume,pdf)
    baseline=json.loads((root/INDEX).read_text())
    old={r["article_id"]:r for r in baseline["articles"] if r["volume"]==volume}
    entries=tei_entries(root/ORIGINAL,volume,manifest)
    if set(old)!={e["article_xml_id"] for e in entries}:
        raise ValueError("Baseline identity mismatch")
    with tempfile.TemporaryDirectory() as work:
        work=Path(work)
        bbox=work/"pages.xhtml"
        subprocess.run(["pdftotext","-bbox-layout",str(pdf),str(bbox)],check=True,timeout=300)
        lines=bbox_lines(bbox,witness["pages"])
        hits=anchor_candidates(entries,lines)
        rows=[propose(e,hits.get(e["article_xml_id"],[]),old[e["article_xml_id"]],
                      witness["pages"],volume) for e in entries]
        # MHC-style batch extraction, reuse ISBE native PDF page copy and
        # exact raster/text verification. Avoid duplicate binaries in Git.
        extracts={}
        cache={}
        with pymupdf.open(pdf) as source:
            for row in rows:
                c=row["candidate"]
                if not c or (old[row["article_id"]].get("extract") or {}).get("whole_article_candidate"):
                    continue
                pair=(c["first_page"],c["last_page"])
                if pair not in extracts:
                    dest=work/f"p{pair[0]:04d}-{pair[1]:04d}.pdf"
                    copy_and_verify(source,*pair,dest,cache)
                    extracts[pair]={"first_page":pair[0],"last_page":pair[1],
                                    "sha256":sha256(dest),"bytes":dest.stat().st_size}
                    dest.unlink()
                row["candidate"]["extract_sha256"]=extracts[pair]["sha256"]
    report={"volume":volume,"source_pdf_sha256":witness["pdf_sha256"],
            "baseline_index_sha256":sha256(root/INDEX),
            "status_counts":dict(Counter(r["status"] for r in rows)),
            "new_provisional_intervals":sum("extract_sha256" in (r["candidate"] or {}) for r in rows),
            "verified_research_extracts":list(extracts.values()),"articles":rows,
            "publication_permitted":False}
    save(output,report)
    print(json.dumps({k:v for k,v in report.items() if k not in ("articles","verified_research_extracts")}))


def merge(root, paths, output):
    ids,manifest=pinned(root)
    baseline=json.loads((root/INDEX).read_text())
    old={r["article_id"]:r for r in baseline["articles"]}
    rows, volumes={},{}
    for path in paths:
        data=json.loads(path.read_text())
        v=data["volume"]
        w,= [w for w in manifest["volumes"] if w["volume"]==v]
        if (v in volumes or data["baseline_index_sha256"]!=sha256(root/INDEX)
            or data["source_pdf_sha256"]!=w["pdf_sha256"] or data["publication_permitted"]):
            raise ValueError("Report pin mismatch")
        receipts={(e["first_page"],e["last_page"]):e["sha256"]
                  for e in data["verified_research_extracts"]}
        for row in data["articles"]:
            ident=row["article_id"]
            if ident in rows or old[ident]["volume"]!=v or old[ident]["source_key"]!=row["source_key"]:
                raise ValueError("Article identity mismatch")
            if row["visual_boundary_verified"] or row["documentary_clean_verified"]:
                raise ValueError("Automated editorial approval prohibited")
            c=row["candidate"]
            if c:
                pair=(c["first_page"],c["last_page"])
                if not 1<=pair[0]<=pair[1]<=w["pages"]:
                    raise ValueError("Invalid candidate range")
                if not (old[ident].get("extract") or {}).get("whole_article_candidate"):
                    if c.get("extract_sha256")!=receipts.get(pair) or pair not in receipts:
                        raise ValueError("Missing extraction receipt")
            rows[ident]=row
        volumes[v]={k:x for k,x in data.items() if k!="articles"}
    if set(volumes)!=set("12345") or set(rows)!={i for i,k in ids}:
        raise ValueError("Incomplete corpus")
    ordered=[rows[i] for i,k in ids]
    summary={"schema":1,"baseline_index_sha256":sha256(root/INDEX),
             "article_count":len(ordered),
             "status_counts":dict(Counter(r["status"] for r in ordered)),
             "additional_provisional_intervals":sum("extract_sha256" in (r["candidate"] or {}) for r in ordered),
             "visual_boundaries_verified":0,"documentary_clean_verified":0,
             "publication_permitted":False}
    save(output,{**summary,"volumes":volumes,"articles":ordered})
    print(json.dumps(summary))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="command",required=True)
    v=sub.add_parser("volume")
    v.add_argument("--volume",choices=list("12345"),required=True)
    v.add_argument("--output",type=Path,required=True)
    m=sub.add_parser("merge")
    m.add_argument("--reports",type=Path,nargs=5,required=True)
    m.add_argument("--output",type=Path,default=REPORT)
    a=parser.parse_args()
    if a.command=="volume":build(Path("."),a.volume,a.output)
    else:merge(Path("."),a.reports,a.output)


if __name__=="__main__":
    main()
