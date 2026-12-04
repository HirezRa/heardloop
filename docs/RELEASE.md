# Release checklist

Cut a Heardloop release from a green `main`, then tag and watch the Release workflow.

1. All Wave / issue PRs for this version are squash-merged; `main` CI is green
   (`gh run list --workflow CI --branch main --limit 1`).
2. Open a bump PR: `VERSION`, `src/backend/pyproject.toml`, `src/backend/uv.lock`,
   `src/frontend/package.json`, `src/frontend/package-lock.json`, and move
   `[Unreleased]` notes into `## [X.Y.Z] - YYYY-MM-DD` in `CHANGELOG.md`.
3. After the bump merges, **CI on main is green before tagging** (required).
4. Create a **signed** annotated tag `vX.Y.Z` on that bump commit (required from v0.16.0 on).
   The Release workflow runs `git verify-tag` against [`.github/allowed_signers`](../.github/allowed_signers)
   and fails on an unsigned or unknown signature.
5. Push the tag; watch the Release workflow; confirm `gh release view vX.Y.Z` is Latest.
   The workflow creates the release with `make_latest: true` and then fails if
   `repos/.../releases/latest` is not this `v*.*.*` tag (guards against a non-product
   release stealing Latest). Never create GitHub Releases for screenshots or other
   non-product assets — put PR shots in a PR comment or skip them.
6. On the owner machine: `scripts\update.ps1 -VerifyTag` (or set `HEARDLOOP_VERIFY_TAG=1`).

If `VERSION` has a dated CHANGELOG section but tag `vVERSION` was never pushed, CI on the
**next** push to `main` fails with `tag vX is missing` until the tag exists. The bump merge
itself is allowed through.

## Signing release tags (SSH)

Release tags are signed with an SSH key. The private key stays on the owner machine; only the
public key is in the repository (`.github/allowed_signers`). Fingerprint:
`SHA256:uskIqH8kZ+7M4djd7izu4QXQRJJ0ei3WintutGHDYCU`.

### Owner one-time setup (signing machine)

```powershell
git config --global gpg.format ssh
git config --global user.signingkey $HOME/.ssh/heardloop_signing.pub
git config --global tag.gpgSign true
# Absolute path to the allowed signers file in your Heardloop clone (or a copy you keep updated):
git config --global gpg.ssh.allowedSignersFile /absolute/path/to/heardloop/.github/allowed_signers
```

Use a tagger email that appears as a principal in `.github/allowed_signers` (same email as
`git config user.email` when you create the tag). Add the same public key on GitHub as a
**Signing Key** (Settings → SSH and GPG keys) so the GitHub UI also shows the tag as verified.

Create and push a signed tag (example):

```powershell
git checkout main
git pull
git tag -s -a vX.Y.Z -m "vX.Y.Z"
git tag -v vX.Y.Z
git push origin vX.Y.Z
```

### Operators (`-VerifyTag` / `--verify-tag`)

`scripts/update.ps1 -VerifyTag` and `scripts/update.sh --verify-tag` (or `HEARDLOOP_VERIFY_TAG=1`)
call `git verify-tag` before changing anything. Point git at the allowed signers file from the
checkout you are updating:

```powershell
git config --global gpg.ssh.allowedSignersFile (Join-Path (Get-Location) '.github\allowed_signers')
```

```bash
git config --global gpg.ssh.allowedSignersFile "$(pwd)/.github/allowed_signers"
```

Without that file configured, verification fails even when the tag is correctly signed. Older
unsigned tags (before v0.16.0) will not pass `-VerifyTag`.
