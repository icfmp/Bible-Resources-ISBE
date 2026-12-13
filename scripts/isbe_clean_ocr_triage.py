#!/usr/bin/env python3
"""Corpus-wide clean-English vs pinned print OCR triage, not documentary review.

Compare full article Latin-token windows (including multiplicity) against the
candidate page range. Shared page context may inflate recall; no score is
a boundary, a printed-reading attestation, or a correction authorization.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
from difflib import SequenceMatcher
import re
import unicodedata
import json
from pathlib import Path
import subprocess
import tempfile

import pymupdf

from scripts.audit_1915_article_ocr_word_counts import (
    assess, bbox_lines, latin_tokens, unique_print_headings,
)
from scripts.guard_1915_print_headword_interleaving import guard_interleaved_headings
from scripts.extend_isbe_navigation import OUTPUT as NAV
from scripts.index_isbe_page_navigation import require
from scripts.isbe_pdf_witness import GAP, pinned, save, volume_witness
from scripts.validate_translation_identity import TEI, XML_ID, sha256
from scripts.verify_isbe_correction_repository import verify_repository, revised_xml
from scripts.consolidate_isbe_locators import crosses_gap
from scripts.extract_isbe_visual_packets import plan_packets, cache_key
from scripts.validate_isbe_documentary_pages import summarize
from scripts.stage_isbe_correction_revisions import parse_ledger

# Recomputable diagnostics are temporary; never retain them with manuscripts.
OUTPUT=Path("workspace/tmp/ocr-triage/clean-ocr-triage.json")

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

def clean_text(article):
    return " ".join(" ".join(c.itertext()) for c in article
                    if not (c.tag==TEI+"head" and c.get("type")=="index"))

def clean_tokens(article):
    return latin_tokens(clean_text(article))

def script_counts(text):
    return dict(Counter(
        script for char in unicodedata.normalize("NFC", text)
        if char.isalpha()
        for script in ("GREEK", "HEBREW", "ARABIC")
        if unicodedata.name(char, "").startswith(script+" ")
    ))

def script_sequences(text):
    """Retain ordered script letters and following combining marks in memory."""
    result=defaultdict(list)
    active=None
    for char in unicodedata.normalize("NFC",text):
        if unicodedata.category(char).startswith("M") and active:
            result[active].append(char)
            continue
        active=next((s for s in ("GREEK","HEBREW","ARABIC")
                     if char.isalpha() and unicodedata.name(char,"").startswith(s+" ")),None)
        if active:
            result[active].append(char)
    return {k:"".join(v) for k,v in result.items()}


def orthographic_screen(source_text,print_text,latin_equal):
    """Separate strict token screening from the deliberately lossy Latin score."""
    old,new=literal_tokens(source_text),literal_tokens(print_text)
    src,ocr=script_sequences(source_text),script_sequences(print_text)
    script_changes=sorted(s for s in set(src)|set(ocr) if src.get(s)!=ocr.get(s))
    result={"literal_token_equal":old==new,"script_sequence_differences":script_changes,
            "literal_equivalence_status":None,"literal_difference_spans":[],
            "historical_fidelity_certified":False}
    if not latin_equal:
        return {**result,"literal_equivalence_status":"latin_difference_already_detected"}
    if old==new:
        return {**result,"literal_equivalence_status":"literal_token_exact_candidate"}
    stress=str.maketrans({"′":"'","’":"'","‘":"'"})
    if [t.translate(stress) for t in old]==[t.translate(stress) for t in new]:
        category="stress_sign_glyph_only"
    elif [t.translate(stress).casefold() for t in old]==[t.translate(stress).casefold() for t in new]:
        category="case_or_stress_sign_glyph_only"
    else:
        category="literal_difference_despite_latin_match"
    if len(old)*len(new)<=4_000_000:
        result["literal_difference_spans"]=[
            {"operation":tag,"source_token_range":[i,j],"print_token_range":[k,l]}
            for tag,i,j,k,l in SequenceMatcher(None,old,new,autojunk=False).get_opcodes()
            if tag!="equal"]
    return {**result,"literal_equivalence_status":category}


def opening_stress_hyphen(text):
    # A diagnostic legacy transcription pattern, not a pronunciation parser.
    # No automatic edit: authorial hyphenation can legitimately look similar.
    opening=re.split(r"[.:;(\n]",text.lstrip(),maxsplit=1)[0][:100]
    return bool(re.search(r"[^\W\d_]['′’]-[^\W\d_]",opening))


def bounded_difference(source_text, print_text):
    """Research-only bidirectional differences; no textual or structural approval."""
    source, printed = latin_tokens(source_text), latin_tokens(print_text)
    src_scripts, ocr_scripts = script_counts(source_text), script_counts(print_text)
    result = {
        "source_words": len(source), "print_words": len(printed),
        "source_scripts": src_scripts, "print_scripts": ocr_scripts,
        "script_count_difference": src_scripts != ocr_scripts,
        "orthographic_screen":orthographic_screen(source_text,print_text,source==printed),
        "source_fourgram_recall": None, "print_fourgram_recall": None,
        "difference_counts": None, "difference_spans": [],
        "structure_assessed": False, "references_assessed": False,
        "script_fidelity_assessed": False, "punctuation_assessed": False,
    }
    if min(len(source), len(printed)) >= 4:
        a, b = grams(source, 4), grams(printed, 4)
        common = sum((a & b).values())
        result["source_fourgram_recall"] = round(common / sum(a.values()), 4)
        result["print_fourgram_recall"] = round(common / sum(b.values()), 4)
    # Exact equality is cheap even for a long article. For nonidentical long
    # spans, bound the quadratic matcher cost and retain both overlap scores.
    if source == printed:
        changes = []
    elif len(source) * len(printed) > 4_000_000:
        return {**result, "status": "bounded_long_span_review"}
    else:
        changes = [(tag, i, j, k, l) for tag, i, j, k, l in
                   SequenceMatcher(None, source, printed, autojunk=False).get_opcodes()
                   if tag != "equal"]
    counts = Counter()
    for tag, i, j, k, l in changes:
        counts["source_different_words"] += j-i
        counts["print_different_words"] += l-k
        counts[tag] += 1
    # Offsets refer to normalized Latin tokens, not raw character offsets.
    # No OCR prose is retained in the public report.
    result["difference_counts"] = dict(counts)
    result["difference_spans"] = [
        {"operation": tag, "source_token_range": [i,j], "print_token_range": [k,l]}
        for tag,i,j,k,l in changes
    ]
    if min(len(source), len(printed)) < 4:
        status = "bounded_short_span_review"
    elif changes or result["script_count_difference"]:
        status = "bounded_differences_detected"
    else:
        status = "bounded_latin_exact_candidate"
    return {**result, "status": status}

def normalized_signature(text):
    return latin_tokens(text), script_counts(text)


def historical_control(baseline, current, printed=None):
    """Article-level positive control on a known, verified revision.

    Reuse current candidate boundaries to isolate comparator performance;
    this is not end-to-end defect recall, and OCR is not ground truth.
    """
    changed = normalized_signature(baseline) != normalized_signature(current)
    before = bounded_difference(baseline, printed) if printed is not None else None
    after = bounded_difference(current, printed) if printed is not None else None
    if not changed:
        status = "revision_not_distinguishable_by_normalization"
    elif before is None:
        status = "baseline_extent_unresolved"
    elif before["status"] == "bounded_differences_detected":
        status = "baseline_article_flagged"
    elif before["status"] == "bounded_latin_exact_candidate":
        status = "baseline_article_not_flagged"
    else:
        status = "baseline_short_or_long_review"
    return {"status": status, "normalized_source_changed": changed,
            "baseline_comparison": before, "current_comparison_status":
            after["status"] if after is not None else None,
            "individual_defect_recall_assessed": False}


def bounded_rows(lines, entries, volume, baseline_texts=None):
    baseline_texts = baseline_texts or {}
    accepted, _ = unique_print_headings(lines, entries)
    reports, _ = assess(lines, entries, accepted)
    reports, _ = guard_interleaved_headings(lines, entries, accepted, reports)
    rows = {}
    for i, (entry, report) in enumerate(zip(entries, reports, strict=True)):
        start, stop = accepted.get(i), accepted.get(i+1)
        if report["ocr_latin_tokens"] is None or start is None or stop is None:
            continue
        first, last = lines[start]["page"], lines[stop]["page"]
        if crosses_gap(volume, [first,last], GAP):
            continue
        # The heading must match literally at the start; never subtract an
        # assumed title length when the OCR heading differs.
        heading = entry["key"]
        line = lines[start]["text"]
        prefix = re.match(r"^\s*"+re.escape(heading)+r"(?=\s|[:,;(]|$)", line)
        if not prefix:
            continue
        print_text = " ".join([line[prefix.end():].lstrip(" :,;"),
                               *(l["text"] for l in lines[start+1:stop])])
        rows[entry["article_xml_id"]] = {
            "first_line": {k:lines[start][k] for k in ("page","column","y")},
            "next_heading_line": {k:lines[stop][k] for k in ("page","column","y")},
            **bounded_difference(entry["source_text"], print_text),
        }
        ident = entry["article_xml_id"]
        if ident in baseline_texts:
            rows[ident]["historical_control"] = historical_control(
                baseline_texts[ident], entry["source_text"], print_text)
    return rows

def observed_plans(ctx, volume):
    # Reuse the same validated active observations and ordered region plans
    # used by the documentary packet renderer. No new boundary inference.
    units=summarize(ctx["nav"],ctx["observations"])["units"]
    ids=[i for i,u in units.items()
         if u["kind"]=="article" and u["boundary_status"]=="complete_observed"
         and u["pages"][0][0]==volume]
    return {p["unit_id"]:p for p in plan_packets(
        ctx["nav"],ctx["observations"],ids)} if ids else {}


def extract_region_text(page, bbox):
    rect=page.rect
    clip=pymupdf.Rect(rect.x0+bbox[0]*rect.width,rect.y0+bbox[1]*rect.height,
                      rect.x0+bbox[2]*rect.width,rect.y0+bbox[3]*rect.height)
    # Text coordinates are unrotated, whereas the visual rectangle follows
    # the displayed page. Match the renderer's normalized coordinate system.
    return page.get_text("text",clip=clip*page.derotation_matrix,sort=True)


def literal_tokens(text):
    """Preserve case, punctuation, diacritics and script; ignore whitespace."""
    return re.findall(r"\w+|[^\w\s]", unicodedata.normalize("NFC", text))


def pattern_count(tokens, pattern):
    return sum(tokens[i:i+len(pattern)]==pattern
               for i in range(len(tokens)-len(pattern)+1)) if pattern else 0


def literal_slot_controls(before, after, region_texts):
    """Contrast local pre/post patterns, not unrelated article differences.

    A grouped edit is not necessarily a single historical error. Exact OCR
    matches are screening evidence only; never certify a printed reading.
    """
    old,new=literal_tokens(before),literal_tokens(after)
    if old==new:
        return [{"status":"normalized_equal"}]
    if len(old)*len(new)>4_000_000:
        return [{"status":"long_slot_review"}]
    regions=[literal_tokens(text) for text in region_texts]
    result=[]
    for group in SequenceMatcher(None,old,new,autojunk=False).get_grouped_opcodes(3):
        a,b=group[0][1],group[-1][2]
        c,d=group[0][3],group[-1][4]
        left,right=old[a:b],new[c:d]
        row={"before_token_range":[a,b],"after_token_range":[c,d]}
        if not left or not right or not any(tag=="equal" and j>i for tag,i,j,k,l in group):
            row["status"]="insufficient_shared_context"
        elif not regions or any(not r for r in regions):
            row["status"]="empty_region_text"
        else:
            counts=[{"before":pattern_count(r,left),"after":pattern_count(r,right)}
                    for r in regions]
            x,y=sum(r["before"] for r in counts),sum(r["after"] for r in counts)
            row["region_matches"]=counts
            row["status"]=("both_patterns" if x and y else
                           "ambiguous_repeat" if max(x,y)>1 else
                           "corrected_pattern_only" if y else
                           "old_pattern_only" if x else "neither_pattern")
        result.append(row)
    return result


def literal_control_rows(ctx, volume, pdf, region_reader=extract_region_text):
    # The repository verifier has already replayed the correction ledger
    # and bound each evidence locator to its historical observation and witness.
    observations={r["observation_id"]:r for r in ctx["observations"]}
    events=[e["proposal"] for e in parse_ledger(ctx["ledger"])
            if ctx["nav"]["articles"][e["proposal"]["article_id"]]["volume"]==volume]
    if not events:
        return []
    results=[]
    cache={}
    with pymupdf.open(pdf) as doc:
        for p in events:
            base={"article_id":p["article_id"],"correction_id":p["correction_id"]}
            if p.get("kind")=="structural":
                for change in p["structural_changes"]:
                    results.append({**base,"change_id":change["change_id"],
                                    "status":"structural_not_assessed"})
                continue
            for change in p["changes"]:
                key=(change["node"],change["part"])
                evidence=[e for e in p["evidence"] if (e["node"],e["part"])==key]
                refs=list(dict.fromkeys((e["observation_id"],e["region_index"]) for e in evidence))
                require(bool(refs),"Missing literal control evidence")
                texts=[]
                for oid,index in refs:
                    observation=observations[oid]
                    require(observation["volume"]==volume,"Literal control witness mismatch")
                    if (oid,index) not in cache:
                        cache[oid,index]=region_reader(
                            doc[observation["page"]-1],observation["regions"][index]["bbox"])
                    texts.append(cache[oid,index])
                for index,row in enumerate(literal_slot_controls(change["before"],change["after"],texts)):
                    results.append({**base,"node":key[0],"part":key[1],
                                    "group_index":index,
                                    "regions":[{"observation_id":oid,"region_index":r} for oid,r in refs],
                                    **row})
    return results


def literal_counts(rows):
    return dict(Counter(r["status"] for r in rows))


def observed_comparisons(pdf, plans, clean, baseline_texts):
    results={}
    if not plans:
        return results
    with pymupdf.open(pdf) as doc:
        for i,plan in plans.items():
            fragments=[extract_region_text(doc[r["physical_page"]-1],r["bbox"])
                       for r in plan["regions"]]
            printed=" ".join(fragments)
            # Do not silently drop uncertain printed headings or empty crops.
            # Report this independent comparison alongside the original path.
            missing=sum(not f.strip() for f in fragments)
            result={"region_plan_sha256":cache_key(plan),
                    "region_count":len(fragments),"empty_text_regions":missing,
                    "heading_normalized":False,
                    "documentary_clean_verified":False}
            if missing:
                result.update(status="observed_region_text_incomplete",
                              comparison=None,historical_control=None)
            else:
                current=clean_text(clean[i])
                comparison=bounded_difference(current,printed)
                result.update(status=comparison["status"],comparison=comparison,
                    historical_control=historical_control(baseline_texts[i],current,printed)
                    if i in baseline_texts else None)
            results[i]=result
    return results


def clean_context(root, ctx=None):
    if ctx is None:
        ctx=verify_repository(root)
    body=revised_xml(ctx).find("./"+TEI+"text/"+TEI+"body")
    return {a.get(XML_ID):a for a in body}

def read_nav(root):
    nav=json.loads((root/NAV).read_text())
    require(nav["schema"]==2 and nav["publication_permitted"] is False,"Invalid navigation")
    return nav

def json_digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
                                    separators=(",",":")).encode("utf-8")).hexdigest()


def engine_identity(root):
    # Include every Python dependency conservatively rather than relying on
    # a hand-maintained import list. No interpreter cache or generated report.
    import sys
    p=subprocess.run(["pdftotext","-v"],capture_output=True,check=True,timeout=10)
    return {"python":list(sys.version_info[:3]),"pymupdf":pymupdf.VersionBind,
            "poppler":(p.stdout+p.stderr).decode("utf-8").splitlines()[0],
            "scripts_sha256":json_digest([(str(f.relative_to(root)),sha256(f))
                for f in sorted((root/"scripts").rglob("*.py"))])}


def volume_input(root,nav,ctx,volume,witness,engine):
    ids=[i for i,r in nav["articles"].items() if r["volume"]==volume]
    wanted=set(ids)
    return json_digest({
        "engine":engine,"volume":volume,"witness":witness,
        "source_sha256":nav["source_sha256"],
        "navigation_sha256":sha256(root/NAV),
        "manuscripts":[(i,sha256(root/"editions/en/classic"/(i+".md"))) for i in ids],
        "corrections":[e for e in parse_ledger(ctx["ledger"])
                       if e["proposal"]["article_id"] in wanted],
        "observations":[r for r in ctx["observations"] if r["volume"]==volume]})


def seal_volume(report):
    return {**report,"payload_sha256":json_digest(report)}


def verify_volume_seal(report):
    raw={k:v for k,v in report.items() if k!="payload_sha256"}
    require(report.get("payload_sha256")==json_digest(raw),"Volume payload digest mismatch")


def retained_volume(retained,volume,input_sha256):
    if retained.get("schema")!=3 or retained.get("publication_permitted") is not False:
        return None
    meta=retained.get("volumes",{}).get(volume,{})
    if meta.get("input_sha256")!=input_sha256:
        return None
    articles=[r for r in retained["articles"] if r["volume"]==volume]
    ids={r["article_id"] for r in articles}
    controls=[r for r in retained["literal_control_rows"] if r["article_id"] in ids]
    report={**meta,"articles":articles,"literal_control_rows":controls}
    verify_volume_seal(report)
    return report


def build(root,volume,output,*,reuse_retained=False):
    nav=read_nav(root)
    _,manifest=pinned(root)
    pdf=root/"witnesses/print/original"/f"volume-{volume}.pdf"
    witness=volume_witness(manifest,volume,pdf)
    ctx=verify_repository(root)
    clean=clean_context(root, ctx)
    baseline_texts={i:clean_text(ctx["articles"][i]) for i in ctx["states"]}
    require(set(clean)==set(nav["articles"]),"Clean article inventory mismatch")
    input_sha=volume_input(root,nav,ctx,volume,witness,engine_identity(root))
    if reuse_retained and (root/OUTPUT).is_file():
        previous=json.loads((root/OUTPUT).read_text(encoding="utf-8"))
        cached=retained_volume(previous,volume,input_sha)
        if cached is not None:
            save(output,cached)
            print(json.dumps({"volume":volume,"screening_cache":"hit","input_sha256":input_sha}))
            return
    print(json.dumps({"volume":volume,"screening_cache":"miss","input_sha256":input_sha}))
    with tempfile.TemporaryDirectory() as tmp:
        bbox=Path(tmp)/"pages.xhtml"
        subprocess.run(["pdftotext","-bbox-layout",str(pdf),str(bbox)],check=True,timeout=300)
        lines=bbox_lines(bbox,witness["pages"])
    # Use the established conservative heading/column/interleaving logic.
    entries=[]
    for i,r in nav["articles"].items():
        if r["volume"]!=volume:
            continue
        raw=clean_text(clean[i])
        tokens=latin_tokens(raw)
        entries.append({"key":r["source_key"],"article_xml_id":i,
                        "source_text":raw,"source_latin_tokens":tokens,
                        "tei_latin_tokens":len(tokens),"opening_latin_tokens":tokens[:16]})
    bounded=bounded_rows(lines,entries,volume,baseline_texts)
    observed=observed_comparisons(pdf,observed_plans(ctx,volume),clean,baseline_texts)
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
        comparison=bounded.get(i,{"status":"bounded_extent_unresolved"})
        control=comparison.pop("historical_control",None)
        if i in baseline_texts:
            if control is None:
                control=historical_control(baseline_texts[i],clean_text(a))
            control["baseline_markdown_sha256"]=ctx["inventory"][i]["source_markdown_sha256"]
        rows.append({"article_id":i,"source_key":r["source_key"],"volume":volume,
                     "source_markdown_sha256":sha256(root/"editions/en/classic"/(i+".md")),
                     "candidate_interval":pair,"candidate_method":r["candidate_method"],
                     **metrics,"opening_stress_hyphen_candidate":opening_stress_hyphen(clean_text(a)),
                     "bounded_comparison":comparison,
                     "historical_control":control,
                     "observed_region_comparison":observed.get(i),
                     "visual_boundary_verified_by_ocr":False,"documentary_clean_verified":False})
    summary={"volume":volume,"input_sha256":input_sha,"source_pdf_sha256":witness["pdf_sha256"],
             "navigation_sha256":sha256(root/NAV),
             "article_count":len(rows),"status_counts":dict(Counter(r["status"] for r in rows)),
             "publication_permitted":False}
    summary["bounded_status_counts"]=dict(Counter(r["bounded_comparison"]["status"] for r in rows))
    summary.update(observed_summary(rows))
    summary["historical_control_counts"]=dict(Counter(
        r["historical_control"]["status"] for r in rows if r["historical_control"] is not None))
    controls=literal_control_rows(ctx,volume,pdf)
    summary["literal_control_counts"]=literal_counts(controls)
    summary["literal_control_groups"]=len(controls)
    save(output,seal_volume({**summary,"articles":rows,"literal_control_rows":controls}))
    print(json.dumps(summary))

def observed_summary(rows):
    observed=[r["observed_region_comparison"] for r in rows
              if r["observed_region_comparison"] is not None]
    controls=[r["historical_control"] for r in observed if r["historical_control"] is not None]
    return {"observed_region_counts":dict(Counter(r["status"] for r in observed)),
            "observed_region_historical_control_counts":dict(Counter(r["status"] for r in controls)),
            "observed_region_articles":len(observed),
            "observed_region_revised_articles":sum(
                r["historical_control"] is not None and r["observed_region_comparison"] is not None
                for r in rows)}


def merge(root,paths,output):
    nav=read_nav(root)
    _,manifest=pinned(root)
    ctx=verify_repository(root)
    clean=clean_context(root,ctx)
    rows,volumes={},{}
    literal_by_volume={}
    engine=engine_identity(root)
    for path in paths:
        d=json.loads(path.read_text())
        v=d["volume"]
        verify_volume_seal(d)
        w,=[w for w in manifest["volumes"] if w["volume"]==v]
        require(d["input_sha256"]==volume_input(root,nav,ctx,v,w,engine),
                "Volume screening inputs differ")
        require(d["article_count"]==len(d["articles"])
                and d["status_counts"]==dict(Counter(r["status"] for r in d["articles"]))
                and d["bounded_status_counts"]==dict(Counter(
                    r["bounded_comparison"]["status"] for r in d["articles"])),
                "Volume summary counts drift")
        require(v not in volumes and d["source_pdf_sha256"]==w["pdf_sha256"] and
                d["navigation_sha256"]==sha256(root/NAV) and not d["publication_permitted"],
                "Volume pin mismatch")
        plans=observed_plans(ctx,v)
        pdf=root/"witnesses/print/original"/f"volume-{v}.pdf"
        volume_witness(manifest,v,pdf)
        controls=literal_control_rows(ctx,v,pdf)
        require(d["literal_control_rows"]==controls and
                d["literal_control_counts"]==literal_counts(controls) and
                d["literal_control_groups"]==len(controls),"Literal control replay drift")
        literal_by_volume[v]=controls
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
            require(r["opening_stress_hyphen_candidate"]==opening_stress_hyphen(clean_text(clean[i])),
                    "Opening pronunciation diagnostic drift")
            control=r["historical_control"]
            require((control is not None)==(i in ctx["states"]),"Historical control inventory mismatch")
            if control is not None:
                require(control["baseline_markdown_sha256"]==ctx["inventory"][i]["source_markdown_sha256"]
                        and control["normalized_source_changed"]==(
                            normalized_signature(clean_text(ctx["articles"][i]))!=
                            normalized_signature(clean_text(clean[i])))
                        and control["individual_defect_recall_assessed"] is False,
                        "Historical control pin or scope mismatch")
                before=control["baseline_comparison"]
                if before is None:
                    require(r["bounded_comparison"]["status"]=="bounded_extent_unresolved"
                            and control["current_comparison_status"] is None,
                            "Historical control extent mismatch")
                else:
                    require(control["current_comparison_status"]==r["bounded_comparison"]["status"],
                            "Historical control current status drift")
                expected=("revision_not_distinguishable_by_normalization"
                          if not control["normalized_source_changed"] else
                          "baseline_extent_unresolved" if before is None else
                          "baseline_article_flagged" if before["status"]=="bounded_differences_detected" else
                          "baseline_article_not_flagged" if before["status"]=="bounded_latin_exact_candidate" else
                          "baseline_short_or_long_review")
                require(control["status"]==expected,"Historical control classification drift")
            region=r["observed_region_comparison"]
            require((region is not None)==(i in plans),"Observed region inventory drift")
            if region is not None:
                require(region["region_plan_sha256"]==cache_key(plans[i])
                        and region["region_count"]==len(plans[i]["regions"])
                        and type(region["empty_text_regions"]) is int
                        and 0<=region["empty_text_regions"]<=region["region_count"]
                        and region["heading_normalized"] is False
                        and region["documentary_clean_verified"] is False,
                        "Observed region pin or scope mismatch")
                if region["empty_text_regions"]:
                    require(region["comparison"] is None and region["historical_control"] is None
                            and region["status"]=="observed_region_text_incomplete",
                            "Incomplete region cannot be scored")
                else:
                    require(region["status"]==region["comparison"]["status"]
                            and (region["historical_control"] is not None)==(i in ctx["states"]),
                            "Observed region comparison mismatch")
                    if region["historical_control"] is not None:
                        require(region["historical_control"]["individual_defect_recall_assessed"] is False
                                and region["historical_control"]["current_comparison_status"]==region["status"]
                                and region["historical_control"]["normalized_source_changed"]==control["normalized_source_changed"],
                                "Observed region control mismatch")
            rows[i]=r
        require(all(d[k]==x for k,x in observed_summary(d["articles"]).items()),
                "Observed region summary drift")
        require(d["historical_control_counts"]==dict(Counter(
            r["historical_control"]["status"] for r in d["articles"] if r["historical_control"] is not None)),
            "Volume historical control counts drift")
        volumes[v]={k:x for k,x in d.items() if k not in ("articles","literal_control_rows")}
    require(set(volumes)==set("12345") and set(rows)==set(nav["articles"]),"Incomplete triage")
    ordered=[rows[i] for i in nav["articles"]]
    summary={"schema":3,"navigation_sha256":sha256(root/NAV),
             "screening_engine":engine,
             "article_count":len(ordered),"status_counts":dict(Counter(r["status"] for r in ordered)),
             "bounded_status_counts":dict(Counter(r["bounded_comparison"]["status"] for r in ordered)),
             "historical_control_counts":dict(Counter(
                 r["historical_control"]["status"] for r in ordered if r["historical_control"] is not None)),
             "historical_control_articles":len(ctx["states"]),
             "historical_control_scope":"Frozen pre-revision articles, current provisional boundaries, article-level flags only",
             "documentary_clean_approvals_claimed":0,"publication_permitted":False}
    require(sum(summary["historical_control_counts"].values())==len(ctx["states"]),"Incomplete historical controls")
    summary.update(observed_summary(ordered))
    summary["observed_region_scope"]="Complete recorded regions, raw embedded OCR including printed headings; not documentary approval"
    controls=[r for v in sorted(literal_by_volume) for r in literal_by_volume[v]]
    summary["literal_control_counts"]=literal_counts(controls)
    summary["literal_control_groups"]=len(controls)
    summary["literal_control_scope"]="Exact local before/after token patterns in historical evidence regions; grouped edits, not individual defect recall"
    save(output,{**summary,"volumes":volumes,"articles":ordered,"literal_control_rows":controls})
    print(json.dumps(summary))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    b=sub.add_parser("volume")
    b.add_argument("--volume",choices=list("12345"),required=True)
    b.add_argument("--output",type=Path,required=True)
    b.add_argument("--reuse-retained",action="store_true")
    m=sub.add_parser("merge")
    m.add_argument("--reports",type=Path,nargs=5,required=True)
    m.add_argument("--output",type=Path,default=OUTPUT)
    a=p.parse_args()
    if a.command=="volume":build(Path("."),a.volume,a.output,reuse_retained=a.reuse_retained)
    else:merge(Path("."),a.reports,a.output)

if __name__=="__main__":
    main()
