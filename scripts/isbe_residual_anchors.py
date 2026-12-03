"""OCR-tolerant headings with independent short/medium body evidence (#163)."""
from collections import defaultdict
from bisect import bisect_right
from difflib import SequenceMatcher
from pathlib import Path
import re
from scripts.audit_1915_article_ocr_word_counts import latin_tokens
from scripts.research_1915_print_pages import normalize
from scripts.isbe_pdf_witness import GAP
from scripts.isbe_structural_anchors import OUTPUT as STRUCTURAL, heading_positions

def deletion_keys(value):
    return {value, *(value[:i]+value[i+1:] for i in range(len(value)))}

def near(a,b):
    if a==b:
        return True
    if min(len(a),len(b))<5 or abs(len(a)-len(b))>1:
        return False
    if len(a)==len(b):
        return sum(x!=y for x,y in zip(a,b))==1
    short,long=sorted((a,b),key=len)
    return short in deletion_keys(long)

def candidates(entries, lines):
    lookup=defaultdict(list)
    max_words=1
    for e in entries:
        name=normalize(e["key"])
        if not name:
            continue
        words=name.split()
        max_words=max(max_words,len(words)+1)
        compact="".join(words)
        for k in deletion_keys(compact):
            lookup[k].append((compact,e["article_xml_id"]))
    out=defaultdict(set)
    for i,line in enumerate(lines):
        text=line["text"].strip()
        raw=list(re.finditer(r"[A-Za-z0-9]+",text))
        for n in range(1,min(max_words,len(raw))+1):
            prefix=text[:raw[n-1].end()]
            compact="".join(normalize(prefix).split())
            letters="".join(c for c in prefix if c.isalpha())
            tail=text[raw[n-1].end():].lstrip()
            punct=not tail or tail[0] in ":;,("
            if not letters or (letters!=letters.upper() and not punct):
                continue
            possible=set()
            for k in deletion_keys(compact):
                possible.update(lookup.get(k,()))
            for target,ident in possible:
                if near(compact,target) and (compact==target or letters==letters.upper()):
                    out[ident].add((i,n,compact==target))
    return out

def evaluate(entry,lines,hits,barriers,count,volume,old):
    source=entry["source_latin_tokens"]
    if not source:
        return "empty_source_requires_review",None
    results=[]
    for i,n,exact_title in sorted(hits):
        loc=lines[i]
        h=old.get("heading_candidate")
        if h and abs(h["page"]-loc["page"])>1:
            continue
        j=bisect_right(barriers,i)
        stop=barriers[j] if j<len(barriers) else len(lines)
        body,pages=[],[]
        budget=min(2500,max(100,len(source)*2+80))
        for line in lines[i:stop]:
            ts=latin_tokens(line["text"])
            body.extend(ts)
            pages.extend([line["page"]]*len(ts))
            if len(body)>budget:
                break
        body,pages=body[n:],pages[n:]
        if not body:
            continue
        if len(source)<=12:
            if len(source)<3 and not exact_title:
                continue
            matches=[p for p in range(min(16,len(body)-len(source)+1))
                     if body[p:p+len(source)]==source]
            if len(matches)!=1 or (len(source)<3 and matches[0]!=0):
                continue
            last=matches[0]+len(source)-1
            evidence={"body_match":"exact","source_words":len(source),"body_offset":matches[0]}
        elif len(source)<=250:
            best=None
            for offset in range(min(16,len(body))):
                for size in sorted({len(source),len(source)-2,len(source)+2,len(source)-5,len(source)+5}):
                    if size<1 or offset+size>len(body):
                        continue
                    matcher=SequenceMatcher(None,source,body[offset:offset+size],autojunk=False)
                    score=matcher.ratio()
                    if not any(b.size>=4 for b in matcher.get_matching_blocks()):
                        continue
                    if best is None or score>best[0]:
                        best=(score,offset,size)
            if best is None or best[0]<(0.88 if exact_title else 0.94):
                continue
            score,offset,size=best
            last=offset+size-1
            evidence={"body_match":"ordered_token_similarity","source_words":len(source),
                      "matched_window_words":size,"ratio":round(score,4),"body_offset":offset}
        else:
            continue
        first=max(1,loc["page"]-1)
        end=min(count,pages[last]+1)
        if first>end or (volume==GAP["volume"] and
                          first<=GAP["before_pdf_page"] and end>=GAP["after_pdf_page"]):
            continue
        results.append({"first_page":first,"last_page":end,"exact_title":exact_title,
                        "heading":{"page":loc["page"],"column":loc["column"],"y":loc["y"]},
                        **evidence})
    if len(results)==1:
        return "provisional_residual_interval",results[0]
    return ("ambiguous" if results else "unresolved"),None

def prepare(entries,lines,old,extra):
    unresolved=[e for e in entries if not extra[e["article_xml_id"]]["prior_method"]
                and not extra[e["article_xml_id"]]["candidate"]]
    hits=candidates(unresolved,lines)
    _,barriers=heading_positions(entries,lines)
    return hits,barriers
