# Releasing

1. While working, list user-visible changes under `## Unreleased` in `CHANGELOG.md`.
2. On GitHub: **Actions → Release → Run workflow** (on `main`). Pick *minor*,
   *patch* or *major*, or type an exact version.

The workflow runs the checks and tests, then sets the version in
`manifest.json`, `const.py` and the card, moves the *Unreleased* entries under the
new version, commits `Release X.Y.Z` to `main`, tags it and creates the GitHub
release with those entries as notes. Home Assistant's Marketplace then offers the
update (**Settings → Updates**); after installing, restart and hard-refresh the
browser.

Nothing is released if the checks fail, *Unreleased* is empty, the tag exists, or
`main` changed while the workflow ran. To see what it would do locally:
`python3 scripts/prepare_release.py --bump minor`, then `git checkout .`.
