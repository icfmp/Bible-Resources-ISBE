# Research illustration and table crops

Use the original SHA-pinned PDF, not OCR text or an enhanced illustration. An explicit asset request identifies the active page observation, observation digest, classified region index, stable unit and asset IDs, normalized crop bbox within that region, kind, caption status and notes.

    python -m scripts.extract_isbe_research_asset --request /tmp/request.json --output /tmp/isbe-asset-001

The helper verifies the documentary ledger, exact original PDF digest, page, region and bounds, then renders a PNG at 300 dpi (configurable). The receipt records the original scan, locator, region, crop geometry, renderer version, pixel and PNG hashes, caption status and restrictions. It neither recognizes captions nor reconstructs tables from images. Keep the actual witness page and transcription separate. Research crops stay outside the repository; no asset redistribution is authorized. No real crop is extracted by this change; synthetic PDF tests check reproducibility and rejection of altered inputs. A publication asset manifest, licensed image packaging and reader presentation remain future gates.
