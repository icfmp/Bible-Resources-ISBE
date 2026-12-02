#!/usr/bin/env python3
"""Generate TEI from committed article manuscripts and the frozen template.

English regression is always allowed. French generation is fail-closed until
every article has actual two-pass evidence and the target header is reviewed.
No module publication is performed here.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
from xml.etree import ElementTree as ET

from scripts.inventory_markdown_migration import SOURCE
from scripts.isbe_markdown_editorial import CLEAN, TARGET, validate_article
from scripts.markdown_translation_bridge import compile_loaded_draft
from scripts.migrate_isbe_manuscripts import canonical_digest, record, reconstruct_english
from scripts.select_translation_pilot import SOURCE_COUNT, SOURCE_SHA256
from scripts.validate_translation_identity import TEI, XML_LANG, entries, read_body, sha256, compare


def restore_target_article(article, row, markdown):
    patch, _ = compile_loaded_draft(row, article, markdown)
    target = copy.deepcopy(article)
    nodes = list(target.iter())
    for unit in patch["articles"][0]["units"]:
        setattr(nodes[unit["node"]], unit["part"], unit["target"])
    return target


def source_tree(root):
    source = root / SOURCE
    if sha256(source) != SOURCE_SHA256:
        raise ValueError("Pinned cleaned English TEI changed")
    tree, body = read_body(source)
    if len(entries(body)) != SOURCE_COUNT:
        raise ValueError("Canonical source count changed")
    return source, tree, body


def save_xml(tree, output):
    if output.exists():
        raise ValueError("Refusing to overwrite existing output")
    output.parent.mkdir(parents=True, exist_ok=True)
    ET.register_namespace("", TEI[1:-1])
    ET.ElementTree(tree).write(output, encoding="utf-8", xml_declaration=True)


def english(root, output):
    source, tree, body = source_tree(root)
    for pos, (ident, _) in enumerate(entries(body)):
        article = body[pos]
        md = (root / CLEAN / (ident + ".md")).read_text(encoding="utf-8")
        body[pos] = reconstruct_english(article, record(article), md)
    save_xml(tree, output)
    digest = canonical_digest(source)
    if canonical_digest(output) != digest:
        output.unlink()
        raise ValueError("Full English XML canonical roundtrip differs")
    return {"edition": "en/classic", "source_sha256": SOURCE_SHA256,
            "canonical_sha256": digest, "reconstructed_sha256": sha256(output),
            "entries": SOURCE_COUNT, "publication_permitted": False}


def reviewed_header(tree, header_path, evidence):
    # Fail closed if there is non-article material other than the header
    # (a future source profile needs its own explicit reviewed manuscripts).
    if [node.tag for node in tree] != [TEI + "teiHeader", TEI + "text"]:
        raise ValueError("Additional non-article material requires an explicit reviewed projection")
    text = tree.find(TEI + "text")
    if [node.tag for node in text] != [TEI + "body"]:
        raise ValueError("Additional text material needs explicit reviewed projection")
    if evidence.get("header_review_completed") is not True:
        raise ValueError("Target header not reviewed")
    if evidence.get("target_header_sha256") != sha256(header_path):
        raise ValueError("Stale target header evidence")
    header = ET.parse(header_path).getroot()
    if header.tag != TEI + "teiHeader":
        raise ValueError("Expected reviewed standalone TEI header")
    header.tail = tree[0].tail
    tree[0] = header


def french(root, output, evidence_path, header_path):
    source, tree, body = source_tree(root)
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    index = entries(body)
    if evidence.get("source_sha256") != SOURCE_SHA256 or evidence.get("language") != "fr":
        raise ValueError("Incorrect edition evidence")
    rows = evidence.get("articles", [])
    by_id = {row["article_id"]: row for row in rows}
    if len(rows) != len(by_id) or set(by_id) != {ident for ident, _ in index}:
        raise ValueError("French generation requires every canonical article's two-pass evidence")
    actual = {p.stem for p in (root / TARGET).glob("*.md")}
    if actual != set(by_id):
        raise ValueError("French generation requires exact manuscript coverage")
    reviewed_header(tree, header_path, evidence)
    for pos, (ident, _) in enumerate(index):
        article = body[pos]
        row = record(article)
        clean = (root / CLEAN / (ident + ".md")).read_bytes()
        target = (root / TARGET / (ident + ".md")).read_bytes()
        validate_article(article, row, clean, target, by_id[ident])
        body[pos] = restore_target_article(article, row, target.decode("utf-8"))
    tree.set(XML_LANG, "fr")
    save_xml(tree, output)
    result = compare(source, output, expected_source_sha256=SOURCE_SHA256,
                     expected_count=SOURCE_COUNT, target_language="fr")
    # compare raises on structural drift; its report is not publication approval.
    return {"edition": "fr", "source_sha256": SOURCE_SHA256,
            "entries": SOURCE_COUNT, "candidate_sha256": sha256(output),
            "identity_validation": result, "independent_editorial_approval_inferred": False,
            "publication_permitted": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--edition", choices=["en", "fr"], required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--header", type=Path)
    args = parser.parse_args()
    if args.edition == "en":
        result = english(args.root.resolve(), args.output.resolve())
    else:
        if args.evidence is None or args.header is None:
            parser.error("French generation requires complete two-pass evidence and reviewed target header")
        result = french(args.root.resolve(), args.output.resolve(), args.evidence, args.header)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k:v for k,v in result.items() if k != "identity_validation"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
