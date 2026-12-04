"""Stage explicitly observed page regions with reproducible render evidence."""
import argparse
import hashlib
import json
from pathlib import Path
import pymupdf
from scripts.index_isbe_page_navigation import build, require
from scripts.validate_isbe_documentary_pages import LEDGER, load_ledger, summarize
from scripts.render_isbe_visual_access import PINS

def prepare(root,request):
    nav=build(root)
    load_ledger(root)
    require(request["schema"]==1,"Unknown request schema")
    _,*old=[json.loads(s) for s in (root/LEDGER).read_text().splitlines()]
    latest={(r["volume"],r["page"]):r for r in old}
    keys={}
    for i,a in nav["articles"].items():
        keys.setdefault((a["volume"],a["source_key"]),[]).append(i)
    v=request["volume"]
    require(v in PINS and nav["volumes"][v]["original_sha256"]==PINS[v][1],"Original witness pin mismatch")
    pdf=root/"witnesses/print/original"/f"volume-{v}.pdf"
    require(hashlib.sha256(pdf.read_bytes()).hexdigest()==PINS[v][1],"Original witness bytes differ")
    rows=[]
    with pymupdf.open(pdf) as doc:
        require(len(doc)==PINS[v][0],"Witness page count differs")
        for p in request["pages"]:
            n=p["page"]
            previous=latest.get((v,n))
            require(all(r["page"]!=n for r in rows),"Duplicate page in request")
            if previous is None:
                require(p.get("supersedes") is None,"New page cannot supersede an observation")
                observation_id=p.get("observation_id",f"v{v}-p{n:04d}-visual-001")
            else:
                require(p.get("supersedes")==previous["observation_id"],"Page already observed; exact latest observation required")
                observation_id=p.get("observation_id")
                require(isinstance(observation_id,str) and bool(observation_id.strip()) and
                        all(r["observation_id"]!=observation_id for r in old+rows),
                        "Revision requires a new unique observation ID")
            pix=doc[n-1].get_pixmap(dpi=144,colorspace=pymupdf.csRGB,alpha=False)
            raw=pix.tobytes("jpg",jpg_quality=90)
            ev=p["render_evidence"]
            require(ev["format"]=="jpeg" and ev["dpi"]==144 and
                    (pix.width,pix.height)==(ev["width"],ev["height"]) and
                    hashlib.sha256(raw).hexdigest()==ev["sha256"],"Reviewed render mismatch")
            regions=[]
            for g in p["regions"]:
                g=dict(g)
                if g["kind"]=="article":
                    key=g.pop("source_key")
                    ids=keys.get((v,key),[])
                    require(len(ids)==1,"Observed key is not unique: "+key)
                    g.update(unit_id=ids[0],label=key,notes="Printed heading or continuation directly observed; canonical identity matched by source key, not textual collation.")
                regions.append(g)
            row={"observation_id":observation_id,"supersedes":p.get("supersedes"),"volume":v,"page":n,
                 "original_sha256":PINS[v][1],"locator":nav["volumes"][v]["pages"][str(n)]["locator"],
                 "observer":"ChatGPT GPT-6.2 visual inspection",
                 "inspection_notes":"Whole-page 144 dpi JPEG directly inspected; exact re-render checked. "+p["notes"],
                 "review_extent":"whole_page","coverage_notes":"Entire visible page including margins and column layout inspected. Approximate region rectangles; no detailed textual or editorial approval claimed.",
                 "printed_folio":{"status":"observed" if p["folio"] else "absent","label":p["folio"],
                                  "notes":"Directly visible." if p["folio"] else "No printed page number visible."},
                 "regions":regions,"render_evidence":ev}
            if p.get("blank_page"):
                row["blank_page"]=True
            rows.append(row)
    report=summarize(nav,old+rows)
    print(json.dumps({k:x for k,x in report.items() if k!="units"}))
    return {"cohort_id":request["cohort_id"],"observations":rows,"article_proposals":[],
            "independent_proposals":[],"reassessment_proposals":[],"comparison_proposals":[],
            "unit_comparison_proposals":[]}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--request",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    batch=prepare(Path("."),json.loads(a.request.read_text()))
    a.output.write_text(json.dumps(batch,ensure_ascii=False,indent=2)+"\n")

if __name__=="__main__":
    main()
