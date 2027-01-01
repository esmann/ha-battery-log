#!/usr/bin/env python3
"""Prepare a release: pick the version, write it everywhere, close the changelog section.

Used by .github/workflows/release.yml. Safe to try locally; undo with `git checkout .`:

    python3 scripts/prepare_release.py --bump minor --notes /tmp/notes.md

Prints the new version on stdout. The version lives in three files (manifest.json,
const.py and the card), all set here. The next version follows the highest of the
git tags and manifest.json, so a tag made without bumping the files is not reused.
"""

from __future__ import annotations

import argparse
from datetime import date
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
COMPONENT = ROOT / "custom_components" / "battery_log"
CHANGELOG = ROOT / "CHANGELOG.md"
SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")

# file -> pattern whose group 2 is the version
VERSION_SPOTS = {
    COMPONENT / "manifest.json": re.compile(r'("version":\s*")([^"]+)(")'),
    COMPONENT / "const.py": re.compile(r'(^VERSION: Final = ")([^"]+)(")', re.M),
    COMPONENT / "www" / "battery-log-card.js": re.compile(r'(^const CARD_VERSION = ")([^"]+)(")', re.M),
}


def fail(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(1)


def parse(version: str) -> tuple[int, int, int] | None:
    m = SEMVER.match(version.strip().removeprefix("v"))
    return tuple(int(x) for x in m.groups()) if m else None  # type: ignore[return-value]


def existing_tags() -> set[str]:
    out = subprocess.run(
        ["git", "tag", "--list"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout
    return set(out.split())


def current_version(tags: set[str]) -> tuple[int, int, int]:
    found = [p for t in tags if (p := parse(t))]
    manifest = parse(json.loads((COMPONENT / "manifest.json").read_text())["version"])
    if manifest:
        found.append(manifest)
    return max(found, default=(0, 0, 0))


def next_version(cur: tuple[int, int, int], bump: str) -> tuple[int, int, int]:
    major, minor, patch = cur
    if bump == "major":
        return (major + 1, 0, 0)
    if bump == "minor":
        return (major, minor + 1, 0)
    return (major, minor, patch + 1)


def set_versions(version: str) -> None:
    for path, pattern in VERSION_SPOTS.items():
        text = path.read_text()
        new, count = pattern.subn(lambda m: f"{m[1]}{version}{m[3]}", text)
        if count != 1:
            fail(f"expected one version in {path.relative_to(ROOT)}, found {count}")
        path.write_text(new)


def close_changelog(version: str) -> str:
    """Move the Unreleased entries under a new version heading; return them."""
    text = CHANGELOG.read_text()
    m = re.search(r"^## Unreleased[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    if not m:
        fail("CHANGELOG.md has no '## Unreleased' section")
    notes = m[1].strip()
    if not notes:
        fail("nothing under '## Unreleased' in CHANGELOG.md: add the changes first")
    section = f"## Unreleased\n\n## {version} — {date.today().isoformat()}\n{notes}\n\n"
    CHANGELOG.write_text(text[: m.start()] + section + text[m.end() :])
    return notes + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--bump", choices=["major", "minor", "patch"], default="minor")
    ap.add_argument("--version", default="", help="exact version instead of --bump, e.g. 1.0.0")
    ap.add_argument("--notes", type=Path, help="write the release notes to this file")
    args = ap.parse_args()

    tags = existing_tags()
    cur = current_version(tags)
    if args.version.strip():
        new = parse(args.version)
        if new is None:
            fail(f"not a version like 1.2.3: {args.version!r}")
        if new <= cur:
            fail(f"{args.version} is not newer than {'.'.join(map(str, cur))}")
    else:
        new = next_version(cur, args.bump)
    version = ".".join(map(str, new))
    if version in tags or f"v{version}" in tags:
        fail(f"tag {version} already exists")

    set_versions(version)
    notes = close_changelog(version)
    if args.notes:
        args.notes.write_text(notes)
    print(version)


if __name__ == "__main__":
    main()
