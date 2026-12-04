"""Reproduce the alternate Toronto witness without altering the Cornell scan."""
import argparse
import json
from pathlib import Path
import subprocess
import pymupdf
from scripts.isbe_pdf_witness import copy_and_verify
from scripts.validate_translation_identity import sha256

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--receipt",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    receipt=json.loads(a.receipt.read_text())
    out=a.output.resolve()
    if out.is_relative_to(Path.cwd().resolve()):
        raise ValueError("Research output must remain outside checkout")
    out.mkdir(parents=True,exist_ok=False)
    pdf=out/"witness.pdf"
    subprocess.run(["curl","-fL","--retry","2","--max-time","600",receipt["source_url"],"-o",str(pdf)],check=True)
    if sha256(pdf)!=receipt["sha256"]:
        raise ValueError("Alternate witness bytes differ")
    seen={r["physical_page"]:r for r in receipt["rendered_pages"]}
    attested={r["printed_folio"]:r["physical_page"] for r in receipt["visual_attestation"]["folio_mapping"] if "printed_folio" in r}
    missing=receipt["visual_attestation"]["missing_cornell_folios_recovered"]
    if missing!=[2887,2888] or [attested[f] for f in missing]!=[77,78]:
        raise ValueError("Missing folio attestation differs")
    with pymupdf.open(pdf) as doc:
        if len(doc)!=receipt["physical_pages"]:
            raise ValueError("Alternate witness page count differs")
        for n in seen:
            detail=out/f"page-{n}.png"
            detail.write_bytes(doc[n-1].get_pixmap(dpi=300,colorspace=pymupdf.csRGB,alpha=False).tobytes("png"))
            if sha256(detail)!=seen[n]["detail_sha256"]:
                raise ValueError("Reviewed page raster differs")
        dest=out/"folios-2887-2888.pdf"
        copy_and_verify(doc,77,78,dest,{})
    result={"alternate_source_sha256":receipt["sha256"],"reviewed_rasters_verified":len(seen),
            "missing_folios":missing,"extract_sha256":sha256(dest),
            "geometry_raster_text_verified":True,"original_cornell_unchanged":True,
            "editorial_collation_complete":False,"publication_permitted":False}
    pdf.unlink()
    (out/"extraction-receipt.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result))

if __name__=="__main__":
    main()
