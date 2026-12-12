#!/usr/bin/env python3
"""Verify frozen inventory, replay revisions and build an isolated candidate commit.

Never update a branch ref. This module is deliberately not a production
correction CLI; structural changes and editorial approval remain separate.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

from scripts.index_isbe_page_navigation import build
from scripts.inventory_markdown_migration import SOURCE
from scripts.migrate_isbe_manuscripts import reconstruct_english, record
from scripts.prepare_isbe_clean_correction import digest, require
from scripts.select_translation_pilot import SOURCE_COUNT, SOURCE_SHA256, stable_xml_fingerprint
from scripts.stage_isbe_correction_revisions import (
    LEDGER, parse_ledger, paths, prepare_delta, replay, verify_state_files,
)
from scripts.validate_isbe_documentary_pages import LEDGER as OBSERVATIONS, load_ledger
from scripts.validate_translation_identity import entries, read_body, sha256

PINS = {
    "editorial/progress.json": "41b4ef791218c8a01664ba4f5d4e252cdc1f0d27",
    "migration/MANUSCRIPT_ROUNDTRIP.json": "84ba8973164a02c7ecfcb8938d98b430cb239a9a",
    "editorial/anomalies.json": "10d4e8930f32f2b90fb087a7daba7bb65cbee50f",
}


def read_text(root, name):
    path = root / name
    return path.read_bytes().decode("utf-8") if path.is_file() else None


def blob_hash(raw):
    return hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest()


def verify_repository(root, *, proposed_french_ids=()):
    """Verify the retained corpus, except French drafts being checked by the caller."""
    root = Path(root)
    require(sha256(root / SOURCE) == SOURCE_SHA256, "Frozen TEI source drift")
    frozen = {}
    for name, pin in PINS.items():
        raw = (root / name).read_bytes()
        require(blob_hash(raw) == pin, "Frozen editorial inventory drift: " + name)
        frozen[name] = json.loads(raw)
    progress = frozen["editorial/progress.json"]
    migration = frozen["migration/MANUSCRIPT_ROUNDTRIP.json"]
    require(progress["source_sha256"] == migration["clean_source_sha256"] == SOURCE_SHA256,
            "Frozen inventory source mismatch")
    require(migration["french_expected"] == migration["french_migrated"] == 5436 and
            not migration["french_blockers"], "Frozen migration incomplete")
    xml, body = read_body(root / SOURCE)
    index = entries(body)
    require(len(index) == len(progress["articles"]) == len(migration["articles"]) == SOURCE_COUNT,
            "Frozen inventory count mismatch")
    articles, inventory = {}, {}
    for pos, ((ident,key), p, m) in enumerate(zip(index,progress["articles"],migration["articles"],strict=True)):
        require((ident,key,pos) == (p["article_id"],p["source_key"],p["source_position"]) ==
                (m["article_id"],m["source_key"],m["source_position"]),
                "Frozen article identity/order mismatch")
        require(p["source_markdown_sha256"] == m["clean_markdown_sha256"] and
                p["target_markdown_sha256"] == m.get("french_markdown_sha256") and
                p["migration_review_flags"] == m.get("migration_review_flags",[]),
                "Frozen manuscript or review flag mismatch")
        article = body[pos]
        require(stable_xml_fingerprint(article) == m["clean_article_sha256"], "Frozen article fingerprint drift")
        articles[ident] = article
        inventory[ident] = p

    proposed = set(proposed_french_ids)
    require(proposed <= inventory.keys(), "Unknown proposed French article identity")
    proposed_paths = {paths(ident)[1] for ident in proposed}

    nav = build(root)
    load_ledger(root)  # Verify observation ledger header, witness pins and all records.
    _, *observations = [json.loads(line) for line in (root / OBSERVATIONS).read_text(encoding="utf-8").splitlines()]
    ledger = read_text(root,LEDGER)
    events = parse_ledger(ledger)
    states, _ = replay(articles,inventory,events,nav,observations)
    read = lambda name: read_text(root,name)
    expected_en, expected_fr, expected_maps = set(),set(),set()
    for ident,p in inventory.items():
        en,fr,mapping = paths(ident)
        expected_en.add(en)
        if p["target_markdown_sha256"] is not None and ident not in proposed:
            expected_fr.add(fr)
        if ident in states:
            verify_state_files(ident,states[ident],read,check_french=ident not in proposed)
            expected_maps.add(mapping)
            continue
        clean = read(en)
        require(clean is not None and digest(clean)==p["source_markdown_sha256"],
                "Unregistered clean manuscript change: " + ident)
        if ident not in proposed:
            target = read(fr)
            require((digest(target) if target is not None else None)==p["target_markdown_sha256"],
                    "Unregistered French manuscript change: " + ident)
        require(read(mapping) is None,"Unregistered revised map: " + ident)
    for folder,pattern,expected in (
        ("editions/en/classic","*.md",expected_en),
        ("editions/fr","*.md",expected_fr),
        ("editorial/corrections/maps","*.json",expected_maps),
    ):
        actual={str(p.relative_to(root)) for p in (root / folder).glob(pattern)}
        if folder == "editions/fr":
            actual -= proposed_paths
        require(actual==expected,"Unexpected manuscript/map inventory: " + folder)
    retained_french = sum(p["target_markdown_sha256"] is not None for p in inventory.values())
    require(retained_french==5436,"French draft count changed")
    return {"root":root,"xml":xml,"body":body,"articles":articles,"inventory":inventory,
            "ledger":ledger,"nav":nav,"observations":observations,"states":states,
            "summary":{"source_articles":len(articles),"french_drafts":retained_french,
                       "revised_articles":len(states),"correction_events":len(events),
                       "publication_permitted":False}}


def revised_xml(context):
    """Rebuild the complete parsed TEI without changing unrelated nodes."""
    import copy
    from scripts.validate_translation_identity import TEI
    xml=copy.deepcopy(context["xml"])
    body=xml.find("./"+TEI+"text/"+TEI+"body")
    before=entries(body)
    for pos,(ident,_) in enumerate(before):
        if ident in context["states"]:
            state=context["states"][ident]
            body[pos]=reconstruct_english(state["article"],record(state["article"]),state["clean"])
    require(entries(body)==before,"Reconstruction changed article inventory")
    return xml


def git(root,*args,env=None,data=None):
    return subprocess.run(["git","-C",str(root),*args],input=data,
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env,check=True).stdout


def candidate_commit(root,expected_head,files,message):
    """Write and read back an isolated Git commit object, never update refs."""
    root=Path(root)
    require(git(root,"rev-parse","HEAD").decode().strip()==expected_head,"Expected HEAD mismatch")
    require(not git(root,"status","--porcelain","--untracked-files=normal"),"Working tree not clean")
    require(bool(files),"Empty candidate delta")
    with tempfile.TemporaryDirectory() as tmp:
        env={**os.environ,"GIT_INDEX_FILE":str(Path(tmp)/"index")}
        git(root,"read-tree",expected_head,env=env)
        for name,value in sorted(files.items()):
            path=Path(name)
            require(not path.is_absolute() and ".." not in path.parts and
                    str(path)==name and not name.startswith(".git/"),"Unsafe tree path")
            raw=value.encode("utf-8")
            blob=git(root,"hash-object","-w","--stdin",data=raw).decode().strip()
            git(root,"update-index","--add","--cacheinfo","100644",blob,name,env=env)
        tree=git(root,"write-tree",env=env).decode().strip()
        changed=set(git(root,"diff-tree","--no-commit-id","--name-only","-r","-z",
                        expected_head,tree).decode().rstrip("\0").split("\0"))
        expected={name for name,value in files.items()
                  if read_text(root,name)!=value}
        require(changed==expected and bool(expected),"Unexpected staged tree delta")
        for name,value in files.items():
            require(git(root,"show",tree+":"+name)==value.encode("utf-8"),
                    "Candidate tree readback differs")
        commit=git(root,"commit-tree",tree,"-p",expected_head,"-m",message).decode().strip()
        require(git(root,"rev-parse",commit+"^").decode().strip()==expected_head and
                git(root,"rev-parse","HEAD").decode().strip()==expected_head,
                "Candidate parent or HEAD changed")
        require(not git(root,"status","--porcelain","--untracked-files=normal"),"Working tree changed")
    return {"candidate_commit":commit,"tree":tree,"expected_head":expected_head,
            "changed_files":sorted(changed),"ref_updated":False}


def prepare_repository_delta(context,proposals):
    return prepare_delta(context["articles"],context["inventory"],context["ledger"],
                         context["nav"],context["observations"],proposals,
                         lambda name: read_text(context["root"],name))
