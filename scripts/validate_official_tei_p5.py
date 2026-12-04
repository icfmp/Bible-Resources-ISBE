#!/usr/bin/env python3
"""Validate a serialized ISBE candidate against the pinned official TEI P5 release.

Requires curl, jing, Java and Saxon HE (Ubuntu: apt install jing).
Uses the exact schema bytes and compiler commit recorded in the source lock.
Runs both positive corpus checks and negative controls; fails closed.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile

from check_tei_p5_svrl import check as record_official_check

INVALID_RNG = """<?xml version="1.0" encoding="utf-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0">
  <teiHeader><fileDesc><titleStmt><title>Invalid control</title></titleStmt>
    <publicationStmt><p>Test</p></publicationStmt>
    <sourceDesc><p>Test</p></sourceDesc></fileDesc></teiHeader>
  <text><body><p type="not-valid-on-p">Bad</p></body></text>
</TEI>
"""

INVALID_SCHEMATRON = """<?xml version="1.0" encoding="utf-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0" xml:lang="en">
  <teiHeader><fileDesc><titleStmt><title>Invalid control</title></titleStmt>
    <publicationStmt><p>Test</p></publicationStmt>
    <sourceDesc><p>Test</p></sourceDesc></fileDesc></teiHeader>
  <text><body><div type="entry" xml:id="isbe-control" n="CONTROL">
    <head type="index">CONTROL</head>
    <p><ref target="#isbe-control" cRef="Bible:Gen.1.1">Gen 1:1</ref></p>
  </div></body></text>
</TEI>
"""

def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as inp:
        for chunk in iter(lambda: inp.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def command(*args):
    print("Running:", " ".join(str(x) for x in args), flush=True)
    subprocess.run([str(x) for x in args], check=True)


# The official release archive is an independent distribution route for the
# same version. Never accept a schema from any route without its original pin.
TEI_RELEASE_ARCHIVE = (
    "https://github.com/TEIC/TEI/releases/download/"
    "P5_Release_4.12.0/tei-4.12.0.zip"
)
TEI_SCHEMA_URLS = {
    "https://www.tei-c.org/Vault/P5/4.12.0/xml/tei/custom/schema/relaxng/tei_all.rng":
        "tei_all.rng",
    "https://www.tei-c.org/Vault/P5/4.12.0/xml/tei/Exemplars/tei_all.isosch":
        "tei_all.isosch",
}


def download(url, dest, *, max_time=90):
    command("curl", "--fail", "--location", "--silent", "--show-error",
            "--connect-timeout", "10", "--max-time", str(max_time),
            "--retry", "1", url, "-o", dest)


def from_release_archive(dest, name, expected):
    archive = dest.parent / "tei-4.12.0-release.zip"
    if not archive.exists():
        temporary = archive.with_suffix(".partial")
        try:
            download(TEI_RELEASE_ARCHIVE, temporary, max_time=240)
            temporary.replace(archive)
        finally:
            temporary.unlink(missing_ok=True)
    # No archive extraction or trust in member paths: only read a matching
    # basename and accept exact original bytes, regardless of ZIP layout.
    with zipfile.ZipFile(archive) as package:
        for member in package.infolist():
            if Path(member.filename).name != name or member.is_dir():
                continue
            if member.file_size > 32 * 1024 * 1024:
                continue
            data = package.read(member)
            if hashlib.sha256(data).hexdigest() == expected:
                dest.write_bytes(data)
                print("Verified pinned schema from official TEI release archive:", name,
                      flush=True)
                return
    raise ValueError(f"No SHA-256-matching schema in official TEI release: {name}")


def get(url, dest, expected=None):
    dest = Path(dest)
    name = TEI_SCHEMA_URLS.get(url) if expected else None
    try:
        download(url, dest)
    except subprocess.CalledProcessError:
        dest.unlink(missing_ok=True)
        if name is None:
            raise
        print("TEI Vault unavailable; trying independent official release archive",
              flush=True)
        from_release_archive(dest, name, expected)
    if expected and digest(dest) != expected:
        raise ValueError(f"Downloaded schema SHA-256 mismatch: {url}")

def saxon(source, sheet, output):
    command("java", "-cp", "/usr/share/java/Saxon-HE.jar",
            "net.sf.saxon.Transform", "-s:" + str(source),
            "-xsl:" + str(sheet), "-o:" + str(output))


def validate(candidate, fidelity_report, manifest_file, output, *, revised_candidate=False):
    candidate, fidelity_report, manifest_file, output = map(
        Path, (candidate, fidelity_report, manifest_file, output))
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    spec = manifest["official_tei_p5"]
    if spec["version"] != "4.12.0":
        raise ValueError("Unapproved TEI version")
    if digest(candidate) != manifest["expected_candidate_sha256"]:
        raise ValueError("Candidate bytes differ from pinned validated digest")
    compiler = spec["compiler"]
    commit = compiler["commit"]
    if not (len(commit) == 40 and all(c in "0123456789abcdef" for c in commit)):
        raise ValueError("Compiler must be pinned to a full commit")
    with tempfile.TemporaryDirectory(prefix="isbe-tei-p5-") as folder:
        temp = Path(folder)
        rng = temp / "tei_all.rng"
        sch = temp / "tei_all.isosch"
        get(spec["relax_ng"]["url"], rng, spec["relax_ng"]["sha256"])
        get(spec["schematron"]["url"], sch, spec["schematron"]["sha256"])
        command("jing", rng, candidate)
        invalid_rng = temp / "invalid-rng.xml"
        invalid_rng.write_text(INVALID_RNG, encoding="utf-8")
        negative = subprocess.run(["jing", str(rng), str(invalid_rng)])
        if negative.returncode == 0:
            raise ValueError("Pinned RELAX NG did not reject invalid paragraph")
        print("Official RELAX NG: corpus PASS and invalid control rejected", flush=True)
        iso = temp / "iso"
        iso.mkdir()
        names = compiler["files"]
        expected_names = [
            "iso_dsdl_include.xsl", "iso_abstract_expand.xsl",
            "iso_svrl_for_xslt2.xsl", "iso_schematron_skeleton_for_saxon.xsl",
        ]
        if names != expected_names:
            raise ValueError("Unexpected Schematron compiler sources")
        for name in names:
            url = ("https://raw.githubusercontent.com/Schematron/schematron/" +
                   commit + "/trunk/schematron/code/" + name)
            get(url, iso / name)
        included = iso / "included.sch"
        expanded = iso / "expanded.sch"
        compiled = iso / "validator.xsl"
        result = iso / "result.svrl"
        bad_result = iso / "negative.svrl"
        saxon(sch, iso / names[0], included)
        saxon(included, iso / names[1], expanded)
        saxon(expanded, iso / names[2], compiled)
        saxon(candidate, compiled, result)
        invalid_sch = iso / "invalid-sch.xml"
        invalid_sch.write_text(INVALID_SCHEMATRON, encoding="utf-8")
        saxon(invalid_sch, compiled, bad_result)
        output.parent.mkdir(parents=True, exist_ok=True)
        summary = record_official_check(
            manifest_path=manifest_file, candidate_path=candidate,
            rng_path=rng, schematron_path=sch,
            svrl_path=result, negative_svrl_path=bad_result,
            source_report_path=fidelity_report, output_path=output,
            revised_candidate=revised_candidate,
        )
        summary["relax_ng_negative_control"] = "PASS"
        output.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
                          encoding="utf-8")
        print(json.dumps(summary, indent=2, ensure_ascii=False), flush=True)
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--candidate", type=Path, required=True)
    p.add_argument("--source-report", type=Path, required=True)
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--revised-candidate", action="store_true",
                   help="Validate a separately pinned technical candidate without asserting historical fidelity")
    a = p.parse_args()
    validate(a.candidate, a.source_report, a.manifest, a.output,
             revised_candidate=a.revised_candidate)


if __name__ == "__main__":
    main()
