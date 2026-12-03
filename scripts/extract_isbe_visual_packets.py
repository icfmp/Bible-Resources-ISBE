#!/usr/bin/env python3
"""On-demand, ordered visual packets from active documentary regions.

Keep immutable whole-page witnesses; do not generate or commit per-article PDFs.
A cache hit is a performance optimization, never documentary approval.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from contextlib import ExitStack
import hashlib
import json
import math
from pathlib import Path
import tempfile

import pymupdf

from scripts.extract_isbe_research_asset import ORIGINAL, render_page_crop
from scripts.index_isbe_page_navigation import build, require
from scripts.stage_isbe_correction_revisions import json_line, observation_digest
from scripts.validate_isbe_documentary_pages import LEDGER, load_ledger, summarize
from scripts.validate_translation_identity import sha256

SCHEMA=1


def cache_key(spec):
    return hashlib.sha256(json_line(spec).encode("utf-8")).hexdigest()


def plan_packets(nav, observations, unit_ids, dpi=300, context_padding=(0,0)):
    require(type(dpi) is int and 72<=dpi<=600,"Invalid render DPI")
    require(bool(unit_ids) and len(unit_ids)==len(set(unit_ids)),"Unique unit IDs required")
    require(isinstance(context_padding,(tuple,list)) and len(context_padding)==2 and
            all(type(p) in (int,float) and 0<=p<=1 for p in context_padding),
            "Invalid normalized context padding")
    pad_x,pad_y=context_padding
    report=summarize(nav,observations)
    latest={(r["volume"],r["page"]):r for r in observations}
    fragments=defaultdict(list)
    wanted=set(unit_ids)
    for (volume,page),row in sorted(latest.items()):
        for index,region in enumerate(row["regions"]):
            uid=region["unit_id"]
            if uid not in wanted:
                continue
            fragments[uid].append({
                "volume":volume,"physical_page":page,
                "printed_folio":row["printed_folio"],"locator":row["locator"],
                "original_sha256":row["original_sha256"],
                "observation_id":row["observation_id"],
                "observation_sha256":observation_digest(row),
                "region_index":index,"bbox":region["bbox"],
                "starts":region["starts"],"ends":region["ends"]})
            if pad_x or pad_y:
                left,top,right,bottom=region["bbox"]
                fragments[uid][-1]["render_bbox"]=[max(0,left-pad_x),max(0,top-pad_y),
                                                   min(1,right+pad_x),min(1,bottom+pad_y)]
    plans=[]
    for uid in unit_ids:
        unit=report["units"].get(uid)
        require(unit is not None and unit["boundary_status"]=="complete_observed",
                "Complete recorded boundaries required; use full pages for "+uid)
        require(bool(fragments[uid]),"Missing article regions")
        plans.append({"schema":SCHEMA,"kind":"documentary_visual_packet",
                      "unit_id":uid,"unit_kind":unit["kind"],
                      "baseline_source_sha256":nav["source_sha256"],
                      "dpi":dpi,"renderer":"PyMuPDF "+pymupdf.VersionBind,
                      "regions":fragments[uid]})
    return plans


def read_cached(folder,spec):
    manifest=json.loads((folder/"receipt.json").read_text(encoding="utf-8"))
    require(manifest["spec"]==spec and manifest["cache_key"]==cache_key(spec),
            "Cached packet specification differs")
    expected_names={"receipt.json"}
    require(len(manifest["fragments"])==len(spec["regions"]),"Cached region count differs")
    for i,fragment in enumerate(manifest["fragments"],1):
        name=f"{i:04d}.png"
        require(fragment["file"]==name,"Cached fragment order differs")
        expected_names.add(name)
        raw=(folder/name).read_bytes()
        require(hashlib.sha256(raw).hexdigest()==fragment["render"]["png_sha256"],
                "Cached packet PNG digest differs")
    require({p.name for p in folder.iterdir()}==expected_names,"Unexpected cached packet files")
    return manifest


def materialize_packets(root,nav,observations,unit_ids,cache,dpi=300,context_padding=(0,0)):
    root,cache=Path(root).resolve(),Path(cache).resolve()
    require(not cache.is_relative_to(root),"Research cache must be outside repository")
    specs=plan_packets(nav,observations,unit_ids,dpi,context_padding)
    cache.mkdir(parents=True,exist_ok=True)
    results=[]
    # Verify and open each required original once per invocation, even for
    # cached packets. Do not repeatedly hash a 50 MB volume for each article.
    with ExitStack() as stack:
        docs={}
        for volume in sorted({r["volume"] for spec in specs for r in spec["regions"]}):
            pdf=root/ORIGINAL/f"volume-{volume}.pdf"
            witness=nav["volumes"][volume]
            require(sha256(pdf)==witness["original_sha256"],"Original witness SHA-256 mismatch")
            doc=stack.enter_context(pymupdf.open(pdf))
            require(len(doc)==len(witness["pages"]),"Original witness page count differs")
            docs[volume]=doc
        for spec in specs:
            key=cache_key(spec)
            dest=cache/key
            hit=dest.exists()
            if hit:
                manifest=read_cached(dest,spec)
            else:
                with tempfile.TemporaryDirectory(prefix=".packet-",dir=cache) as tmp:
                    folder=Path(tmp)/"packet"
                    folder.mkdir()
                    fragments=[]
                    page_pixels={}
                    for i,region in enumerate(spec["regions"],1):
                        page=docs[region["volume"]][region["physical_page"]-1]
                        raw,render=render_page_crop(page,region.get("render_bbox",region["bbox"]),dpi)
                        name=f"{i:04d}.png"
                        (folder/name).write_bytes(raw)
                        fragments.append({"file":name,"render":render})
                        scale=dpi/72
                        page_pixels[(region["volume"],region["physical_page"])]=(
                            math.ceil(page.rect.width*scale)*math.ceil(page.rect.height*scale))
                    manifest={"spec":spec,"cache_key":key,"fragments":fragments,
                              "full_page_pixels_estimate":sum(page_pixels.values()),
                              "cropped_pixels":sum(r["render"]["width"]*r["render"]["height"] for r in fragments),
                              "enhancement_applied":False,
                              "historical_fidelity_machine_certified":False,
                              "publication_permitted":False}
                    (folder/"receipt.json").write_text(json_line(manifest)+"\n",encoding="utf-8")
                    try:
                        folder.rename(dest)
                    except OSError:
                        # A concurrent producer may have completed the same key.
                        if not dest.is_dir():
                            raise
                        manifest=read_cached(dest,spec)
                        hit=True
                    else:
                        manifest=read_cached(dest,spec)
            results.append({"unit_id":spec["unit_id"],"cache_hit":hit,
                            "receipt":str(dest/"receipt.json"),
                            "images":[str(dest/r["file"]) for r in manifest["fragments"]],
                            "full_page_pixels_estimate":manifest["full_page_pixels_estimate"],
                            "cropped_pixels":manifest["cropped_pixels"]})
    return results


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path("."))
    parser.add_argument("--unit",action="append",required=True)
    parser.add_argument("--cache",type=Path,required=True)
    parser.add_argument("--dpi",type=int,default=300)
    parser.add_argument("--context-padding",type=float,nargs=2,default=(0,0),
                        metavar=("X","Y"),help="Normalized context margin, not a boundary revision")
    args=parser.parse_args()
    root=args.root.resolve()
    nav=build(root)
    load_ledger(root)
    _,*observations=[json.loads(line) for line in (root/LEDGER).read_text(encoding="utf-8").splitlines()]
    result=materialize_packets(root,nav,observations,args.unit,args.cache,args.dpi,args.context_padding)
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()
