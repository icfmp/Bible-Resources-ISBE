"""Research-only visual transport from immutable witnesses.

A preview is for boundaries and layout, not a fidelity certification.
"""
import base64
import hashlib
import json
from pathlib import Path
import textwrap

import pymupdf

PINS = {
    "1": (714, "f1232371fec1df1382692b2f1be8993fb1d594eda46170aaccd6337ce98a29f5"),
    "2": (739, "e8ad1d382b79ee40701983ffee89201193585a0e4542fb0c52b99cbff6ad2cb1"),
    "3": (756, "aeaf03d5365375ec39c697ae8e79f9717d134ed1e6e4bd6095261e9d98995a2d"),
    "4": (746, "f55a4b76ce0596c36c51428fec422fe1153a589181ea72ebb54577544200e962"),
    "5": (760, "8646ff71f4f36208887465e3263436f73b6e81fb58902ecea21cd021c74e5a0f"),
}


def plan(request):
    if set(request) != {"volume", "pages", "mode"}:
        raise ValueError("Invalid visual request fields")
    v, pages, mode = request["volume"], request["pages"], request["mode"]
    if v not in PINS or mode not in ("preview", "detail") or not isinstance(pages, list):
        raise ValueError("Invalid volume, pages or render mode")
    if not pages or len(pages) > 60 or any(type(p) is not int or not 1 <= p <= PINS[v][0] for p in pages):
        raise ValueError("Request must contain 1–60 valid physical pages")
    if pages != sorted(set(pages)):
        raise ValueError("Pages must be unique and ordered")
    group = 4 if mode == "preview" else 1
    return [{"volume": v, "pages": pages[i:i+group], "mode": mode}
            for i in range(0, len(pages), group)]


def render(root, request):
    v, pages, mode = request["volume"], request["pages"], request["mode"]
    if len(plan(request)) != 1:
        raise ValueError("Render one bounded group at a time")
    count, pin = PINS[v]
    pdf = Path(root) / "witnesses/print/original" / f"volume-{v}.pdf"
    if hashlib.sha256(pdf.read_bytes()).hexdigest() != pin:
        raise ValueError("Original witness SHA-256 mismatch")
    print("ISBE_WITNESS_SHA256=" + pin)
    dpi, fmt = (144, "jpg") if mode == "preview" else (300, "png")
    with pymupdf.open(pdf) as doc:
        if len(doc) != count:
            raise ValueError("Original page count mismatch")
        for n in pages:
            pix = doc[n-1].get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False)
            raw = pix.tobytes("jpg", jpg_quality=90) if fmt == "jpg" else pix.tobytes("png")
            encoded = base64.b64encode(raw).decode("ascii")
            print(f"ISBE_PAGE_BEGIN {n} {hashlib.sha256(raw).hexdigest()} {pix.width} {pix.height} {len(encoded)}")
            for i,chunk in enumerate(textwrap.wrap(encoded,3072)):
                print(f"ISBE_PAGE_DATA {n} {i} {chunk}")
            print(f"ISBE_PAGE_END {n}")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--group")
    args = parser.parse_args()
    if args.plan is not None and args.group is None:
        print(json.dumps({"include": plan(json.loads(args.plan.read_text()))}, separators=(",",":")))
    elif args.group is not None and args.plan is None:
        render(Path("."), json.loads(args.group))
    else:
        parser.error("Provide exactly one mode")
