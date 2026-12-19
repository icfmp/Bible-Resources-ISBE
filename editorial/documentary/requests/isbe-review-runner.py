import json
import os
from pathlib import Path

from scripts.extract_isbe_visual_packets import materialize_packets
from scripts.integrate_isbe_candidate import verify_complete_repository
from scripts.prepare_isbe_clean_correction import digest, require
from scripts.prepare_isbe_literal_review_batch import prepare
from scripts.record_isbe_documentary_comparisons import prepare_comparison_delta
from scripts.stage_isbe_correction_revisions import LEDGER, json_line, parse_ledger
from scripts.validate_isbe_documentary_pages import LEDGER as OBSERVATIONS
from scripts.validate_translation_identity import sha256
from scripts.verify_isbe_correction_repository import candidate_commit, prepare_repository_delta, read_text

root = Path(".")
tmp = Path(os.environ["RUNNER_TEMP"])
request = json.loads((tmp / "isbe-pilot-request.json").read_text(encoding="utf-8"))
require(sha256(root / "witnesses/print/original/volume-1.pdf") == request.pop("pdf_sha256"),
        "Unexpected witness checksum")
summary = request.pop("summary")
observations = request.pop("observations")
receipt = json.loads((root / "witnesses/print/page-supplement/RECEIPT.json").read_text())
for row in observations:
    row["locator"] = receipt["volumes"][row["volume"]]["page_locator"][str(row["page"])]
ledger_path = root / OBSERVATIONS
base_ledger = ledger_path.read_bytes()
require(base_ledger.endswith(b"\n"), "Incomplete observation ledger")
candidate_ledger = base_ledger + "".join(json_line(row) + "\n" for row in observations).encode("utf-8")
ledger_path.write_bytes(candidate_ledger)
try:
    context = verify_complete_repository(root)
    entries = request["entries"]
    packets = materialize_packets(root, context["nav"], context["observations"],
                                  [entry["article_id"] for entry in entries],
                                  tmp / "pilot-packets", dpi=300, context_padding=(0.02, 0.06))
    receipts = {packet["unit_id"]: json.loads(Path(packet["receipt"]).read_text())
                for packet in packets}
    for entry in entries:
        path = "editions/en/classic/" + entry["article_id"] + ".md"
        require(digest(read_text(root, path)) == entry["source_markdown_sha256"],
                "Reviewed English byte mismatch")
        receipt = receipts[entry["article_id"]]
        expected = entry.pop("reviewed_regions")
        entry["packet_renderer"] = receipt["spec"]["renderer"]
        entry["regions"] = []
        require(len(expected) == len(receipt["spec"]["regions"]), "Observed region count differs")
        for locator, region, fragment in zip(expected, receipt["spec"]["regions"],
                                               receipt["fragments"], strict=True):
            require((locator["observation_id"], locator["region_index"], locator["page_label"]) ==
                    (region["observation_id"], region["region_index"], region["printed_folio"]["label"]),
                    "Observed region locator differs")
            entry["regions"].append({**locator, "image_sha256": fragment["render"]["png_sha256"]})
    batch, report = prepare(root, request)
    print("PILOT_PREFLIGHT=" + json.dumps(report, ensure_ascii=False), flush=True)
    require(not report["rejected_articles"], "Fix rejected entries before retaining the batch")
    for proposal in batch["article_proposals"]:
        proposal["rationale"] = proposal["rationale"].replace(
            "directly inspected historical crops", "directly inspected regions of the historical facsimile"
        )
    for comparison in batch["comparison_proposals"]:
        before, separator, after = comparison["notes"].partition(" Directly inspected ")
        if separator:
            _, separator, hashes = after.partition(", image SHA-256 ")
            require(bool(separator), "Missing reproduced image hashes")
            comparison["notes"] = (before + " Compared the specified regions in page images rendered "
                                   "from the verified local facsimile. Reproduced 300 dpi region "
                                   "images for the evidence check, SHA-256 " + hashes)
    files = prepare_repository_delta(context, batch["article_proposals"])
    corrections = parse_ledger(files[LEDGER])
    comparisons, _ = prepare_comparison_delta(context, batch["comparison_proposals"], corrections)
    files.update(comparisons)
finally:
    ledger_path.write_bytes(base_ledger)
files[str(OBSERVATIONS)] = candidate_ledger.decode("utf-8")
files["docs/TRANSLATION_WORKFLOW.md"] = (tmp / "isbe-review-workflow.md").read_text(encoding="utf-8")
message = ("Collate ISBE from Algum to Allegiance (#163)\n\n" + summary)
candidate = candidate_commit(root, os.environ["ISBE_PILOT_BASE"], files, message)
(tmp / "isbe-pilot-candidate.json").write_text(json.dumps(candidate), encoding="utf-8")
print("PILOT_CANDIDATE=" + candidate["candidate_commit"], flush=True)
