"""Collect fixed public official documents; never copy private Career data."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from urllib.request import urlopen

REVISION = "40e33e492dbf4af6172997f4e3238a32e56cbe26"  # FastAPI 0.115.0
SOURCES = {
    "fastapi-features.md": "docs/en/docs/features.md",
    "fastapi-first-steps.md": "docs/en/docs/tutorial/first-steps.md",
    "fastapi-deployment.md": "docs/en/docs/deployment/manually.md",
}


def collect(root):
    root = Path(root)
    docs = root / "documents"
    docs.mkdir(parents=True, exist_ok=True)
    if (root / "sources.json").exists() or any(docs.iterdir()):
        raise ValueError("Use a fresh snapshot directory; existing evidence is never overwritten")
    manifest = {"data_type": "real_public_data", "sources": []}
    for filename, upstream in SOURCES.items():
        url = f"https://raw.githubusercontent.com/fastapi/fastapi/{REVISION}/{upstream}"
        with urlopen(url, timeout=30) as response:
            raw = response.read(1_048_577)
        if len(raw) > 1_048_576:
            raise ValueError("Document exceeds 1 MiB")
        raw.decode("utf-8")
        (docs / filename).write_bytes(raw)
        manifest["sources"].append({"file": filename, "url": url, "revision": REVISION,
            "collected_at": datetime.now(timezone.utc).isoformat(), "sha256": hashlib.sha256(raw).hexdigest(),
            "license": "MIT", "license_url": f"https://github.com/fastapi/fastapi/blob/{REVISION}/LICENSE",
            "authorization": "Public official technical documentation; local evaluation snapshot"})
    (root / "sources.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    print(json.dumps(collect(parser.parse_args().state), indent=2))
