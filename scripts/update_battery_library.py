#!/usr/bin/env python3
"""Refresh the vendored copy of the Battery Notes device library.

Battery Notes (https://github.com/andrew-codechimp/HA-Battery-Notes) by
Andrew Jackson is MIT licensed. Its author asks third parties to ship their own
copy instead of letting clients download from the repo at runtime, so this
script is run by a developer before a release, never by Home Assistant.

Usage: python3 scripts/update_battery_library.py [git-ref]   (default: main)
"""

from __future__ import annotations

import datetime as dt
import json
import pathlib
import sys
import urllib.request

REPO = "andrew-codechimp/HA-Battery-Notes"
DEST = pathlib.Path(__file__).resolve().parent.parent / "custom_components/battery_log/library"
UA = {"User-Agent": "battery-log-library-updater"}


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as resp:
        return resp.read()


def main() -> None:
    ref = sys.argv[1] if len(sys.argv) > 1 else "main"
    commit = json.loads(fetch(f"https://api.github.com/repos/{REPO}/commits/{ref}"))
    sha = commit["sha"]
    raw = f"https://raw.githubusercontent.com/{REPO}/{sha}"

    library = json.loads(fetch(f"{raw}/library/library.json"))
    devices = library.get("devices")
    if not isinstance(devices, list) or not devices:
        sys.exit("library.json has no devices; refusing to overwrite")
    license_text = fetch(f"{raw}/LICENSE").decode()
    if "MIT License" not in license_text:
        sys.exit("Upstream LICENSE is no longer MIT; review before updating!")

    DEST.mkdir(parents=True, exist_ok=True)
    (DEST / "library.json").write_text(json.dumps(library, ensure_ascii=False, indent=1) + "\n")
    (DEST / "LICENSE").write_text(license_text)
    source = {
        "name": "Battery Notes device library",
        "author": "Andrew Jackson and Battery Notes contributors",
        "repository": f"https://github.com/{REPO}",
        "license": "MIT",
        "commit": sha,
        "commit_date": commit["commit"]["committer"]["date"],
        "fetched_at": dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat(),
        "device_count": len(devices),
    }
    (DEST / "SOURCE.json").write_text(json.dumps(source, indent=2) + "\n")
    print(f"Updated library: {len(devices)} devices from {REPO}@{sha[:10]}")


if __name__ == "__main__":
    main()
