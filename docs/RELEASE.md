# Release checklist

Cut a Heardloop release from a green `main`, then tag and watch the Release workflow.

1. All Wave / issue PRs for this version are squash-merged; `main` CI is green
   (`gh run list --workflow CI --branch main --limit 1`).
2. Open a bump PR: `VERSION`, `src/backend/pyproject.toml`, `src/backend/uv.lock`,
   `src/frontend/package.json`, `src/frontend/package-lock.json`, and move
   `[Unreleased]` notes into `## [X.Y.Z] - YYYY-MM-DD` in `CHANGELOG.md`.
3. After the bump merges, **CI on main is green before tagging** (required).
4. Create an annotated tag `vX.Y.Z` on that bump commit (signed from v0.16.0 on; see
   signing notes in INSTALL and the allowed signers file).
5. Push the tag; watch the Release workflow; confirm `gh release view vX.Y.Z` is Latest.
6. On the owner machine: `scripts\update.ps1` (use `-VerifyTag` when signatures are required).

If `VERSION` has a dated CHANGELOG section but tag `vVERSION` was never pushed, CI on the
**next** push to `main` fails with `tag vX is missing` until the tag exists. The bump merge
itself is allowed through.
