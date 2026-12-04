"""Identify candidate missing folios in a separate historical witness; no automatic recovery claim."""
import base64
import hashlib
import json
from pathlib import Path
import re
import sys
import textwrap
import pymupdf

def inspect(root):
    pdf=root/"witness.pdf"
    meta=json.loads((root/"metadata.json").read_text())
    assert meta["metadata"]["identifier"]=="bibleencyclopedi05orruoft"
    sha=hashlib.sha256(pdf.read_bytes()).hexdigest()
    with pymupdf.open(pdf) as doc:
        candidates={}
        for i in range(min(len(doc),160)):
            page=doc[i]
            top=page.get_text(clip=pymupdf.Rect(0,0,page.rect.width,page.rect.height*.15))
            for match in re.findall(r"(?<!\d)288[6-9](?!\d)",top):
                candidates.setdefault(match,[]).append(i+1)
        print("TORONTO_CANDIDATES="+json.dumps(candidates),flush=True)
        if all(len(candidates.get(str(n),[]))==1 for n in range(2886,2890)):
            pages=[candidates[str(n)][0] for n in range(2886,2890)]
        else:
            # Cornell physical page 78 shows 2886, and the next page shows
            # 2889. Review the corresponding neighborhood, not an asserted mapping.
            pages=list(range(76,84))
        assert all(1<=n<=len(doc) for n in pages)
        receipt={"identifier":meta["metadata"]["identifier"],"source_url":"https://archive.org/download/bibleencyclopedi05orruoft/bibleencyclopedi05orruoft.pdf","sha256":sha,"physical_pages":len(doc),"catalogue":{k:meta["metadata"].get(k) for k in ("title","date","publisher","contributor","scanner","language","licenseurl","rights")},"ocr_candidates":candidates,"rendered_pages":[],"historical_fidelity_machine_certified":False,"publication_permitted":False}
        for n in pages:
            page=doc[n-1]
            detail=page.get_pixmap(dpi=300,colorspace=pymupdf.csRGB,alpha=False).tobytes("png")
            (root/f"page-{n}.png").write_bytes(detail)
            preview=page.get_pixmap(dpi=144,colorspace=pymupdf.csRGB,alpha=False).tobytes("jpg",jpg_quality=90)
            record={"physical_page":n,"detail_sha256":hashlib.sha256(detail).hexdigest(),"preview_sha256":hashlib.sha256(preview).hexdigest()}
            receipt["rendered_pages"].append(record)
            encoded=base64.b64encode(preview).decode("ascii")
            print(f"TORONTO_PAGE_BEGIN {n} {record['preview_sha256']} {len(encoded)}")
            for j,chunk in enumerate(textwrap.wrap(encoded,3072)):
                print(f"TORONTO_PAGE_DATA {n} {j} {chunk}")
            print(f"TORONTO_PAGE_END {n}",flush=True)
        (root/"receipt.json").write_text(json.dumps(receipt,indent=2)+"\n")
        print("TORONTO_RECEIPT="+json.dumps(receipt),flush=True)

if __name__=="__main__":
    inspect(Path(sys.argv[1]))
