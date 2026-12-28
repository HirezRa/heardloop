# Changelog

All notable changes to Heardloop are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- When review is required, the worker no longer publishes a scheduled post whose current version was not approved; such posts fail with `approval_required`. Approve them and schedule them again after upgrading.

### Fixed

- When review is required, a post can be scheduled or published only after its current version is approved.
- The post list loads related data in a fixed number of queries instead of several per post.
- Post search, status filters and tab counts run on the server, and post lists page with "Load more".
- The worker claims one post at a time, so several workers cannot collide on a post waiting in a batch.

## [0.19.0] - 2026-12-25

Voice and learning wave: voice profile and its export, ask before write, onboarding wizard, hook
library, and "what worked" in Reports.

### Added

- Voice and context profile per workspace (#81): voice, audience, story bank, topics, never-say words,
  and private notes in Settings. Private notes never go to the AI; the rest are sent only with assist
  requests. Editors and owners can edit; viewers read-only. Never-say and story-bank numbers feed the
  pre-publish checklist. Cloud AI shows a leave-machine warning on the profile screen.
- Export and import the voice profile as a `.zip` of Markdown files (#82): `voice.md`, `audience.md`,
  `story-bank.md`, `rules.md` and `AGENTS.md`. Import previews a per-file diff, then merges, replaces or
  keeps each file. Private notes are never exported or changed. Strict limits (1 MB zip, 200 KB per file,
  10 entries, allowed names only, no folders, links or encrypted entries, zip-bomb ratio guard).
- Ask before write (#83): "Draft from this idea" on idea cards and in the editor. The AI first asks two or
  three short questions about missing facts; answer, skip a question or write anyway. Answers can be saved to
  the story bank with one click. Questions and the draft are not stored until you create the draft or
  replace the text. Without AI the button explains how to connect it.
- Onboarding wizard for the voice profile (#84): five steps (analytics import, a short questionnaire, three
  texts you wrote yourself, review, save). Editors and owners see a one-time prompt while the profile is empty;
  "Finish later" keeps the progress in this browser and the wizard stays on the profile screen. With AI the
  draft is written from your answers and texts; without AI your answers become the draft. Private notes and
  the "what worked" setting are kept; the sample texts are never stored.
- Hook library (#85): the editor's "Openings that worked" lists the openings of published posts (the text
  before "see more", same cut as the pre-publish check) with impressions and engagement rate, best first. The
  openings are extracted without AI and kept with the post. With AI, "3 hooks" suggests three openings for the
  current text; each shows the closest past opening and how it did, and "Use this opening" replaces only the
  first sentence.
- "What worked" in Reports (#90): per audience, for posts published in the last 30 or 90 days, the top posts
  by engagement rate and patterns in opening traits, media type and 3-hour publish blocks (audience time).
  Computed from your own numbers, no AI. A section needs at least 5 measured posts, otherwise it says "not
  enough data yet"; every line is labelled "worth testing". The same lines (numbers and trait names, never
  post text) are passed to the writing assistant unless "Send what worked insights" is off in the profile.

### Changed

- Dependencies: ``uvicorn`` 0.55.0, ``httpx`` 0.29.0; frontend ``@types/react`` 19.3.3, Vite 8.4.0,
  ``@vitejs/plugin-react`` 6.3.0, Playwright 1.65.1; backend Python image digest refresh;
  ``softprops/action-gh-release`` 3.0.5. Dependabot skips PostgreSQL and Python major runtime bumps
  (planning: #189, #190).


## [0.18.2] - 2026-12-08

Ideas tab layout: capture form, quieter filters, clearer cards.

### Changed

- Ideas capture: labels above fields, full-width text, topic/format/add on one row; empty add focuses
  the field and shows an inline error. Filters appear only with more than five ideas; topic/format
  selects only when those tags exist.
- Idea cards: text first, muted meta chips and date, no status badge; promote is an outline action,
  delete a quiet danger button with confirm. "New idea" is hidden while already on the Ideas tab.

## [0.18.1] - 2026-12-08

Idea backlog UX: ideas save reliably and live on their own tab.

### Fixed

- Saving an idea from Posts creates ``status=idea`` (quick capture sends ``as_idea: true`` without
  requiring a LinkedIn account). Failed saves show an error next to the actions. Promote requires
  an account when the idea has none.

### Changed

- Posts tabs: compose · posts (excluding ideas) · ideas. "New idea" opens the ideas tab and focuses
  capture. Ideas use a short note form (text, topic, format); promote / edit / delete on the card.
  Deep-linked ideas use a slim editor. Status badge label is singular Idea / \u05e8\u05e2\u05d9\u05d5\u05df.

## [0.18.0] - 2026-12-07

Writing and planning wave: starter templates, pre-publish warnings, schedule time picker, posting
streak, idea backlog, and repurpose.

### Added

- Format starter pack (#79): twenty-four ready templates (12 English, 12 Hebrew) importable from
  Templates. Skips names that already exist; never overwrites. Placeholders match the existing
  template system (``{{name}}``, ``{{topic}}``, and similar).
- Pre-publish check (#80): live warnings in the post editor before submit/schedule/publish —
  hook vs "see more", hashtag count (3-5), URL in body, mixed-direction lines, foreign scripts,
  and hooks for never-say / story-bank numbers. Warnings only; never blocks.
- Schedule time picker (#117): clock popover next to the schedule time (24h, 5-minute steps,
  keyboard arrows, quick picks, audience/workspace time zone). Typing stays possible and wins.
  Campaign dates stay date-only.
- Posting streak (#88): calendar shows consecutive weeks with a published post, a suggested next
  format, and the weekly digest includes a streak line.
- Idea backlog (#86): status before draft with optional topic/format tags. Ideas can be created in
  Posts, filtered as Ideas / \u05e8\u05e2\u05d9\u05d5\u05e0\u05d5\u05ea, edited, and promoted to
  draft. They cannot be scheduled or published until then. Calendar, approvals, reports and CSV
  ignore them (published-only / pending-approval paths).
- Repurpose a strong post (#87): from a published post, copy into a new draft (no AI required), or
  shorten / translate / reformat via the existing assist path (clean_output + foreign_script
  warning, Settings model). Approval still applies to the new draft.

## [0.17.5] - 2026-12-05

Settings tabs: Backup and AI assistant move to their own tabs; logical order with groups.

### Changed

- Settings sub-nav order: Appearance, Sign-in & security, Workspace, Members, AI assistant,
  Webhook, Backup & restore, Activity log, About — with group headings (Personal / Workspace /
  Connections / System). Backup (plus settings export/import) leaves Workspace; AI leaves About.
- Deep links ``?tab=ai`` and ``?tab=backup``; legacy ``?tab=about#ai-check`` / ``&ai=1`` open AI;
  backup e-mail and notification links use ``tab=backup``. Keyboard arrows (RTL-aware) and Home/End;
  narrow screens scroll the tab row horizontally.
- Hebrew UI label for Workspace uses the Hebrew phrase for workspace (not the English word).


### Fixed

- Model field is always a real ``<select>`` (plus optional filter when there are many models) so
  the full list is visible; keep "Other name…" for manual entry. The previous ``datalist`` hid
  options that did not match the saved value.
- ``/api/v1/ai/models`` uses a per-user token bucket (6/minute), separate from the check cooldown;
  429 responses include ``Retry-After``. The UI reuses a list fetched in the last 30 seconds and
  retries once after ``Retry-After`` so opening the card then pressing Check does not fail.

## [0.17.3] - 2026-12-05

AI settings model switch after save, cleaner assist output, tone row layout.

### Fixed

- Check connection always reloads the model list first and keeps the current selection; refresh-list
  control; list loads when opening saved settings.
- Assist prompts forbid extra hashtags/junk; Ollama temperature 0.2 for rewrite/fix/translate (0.4 with
  tone); post-process strips trailing hashtag junk and flags foreign-script words with a UI warning
  (no silent rewrite).
- Tone control on its own row with an inline label (e.g. "Tone: Keep as is").

## [0.17.2] - 2026-12-05

AI settings acceptance fixes after v0.17.1 (cold Ollama load, empty model, RTL copy).

### Fixed

- nginx `location ^~ /api/v1/ai/` (and post assist) `proxy_read_timeout 180s` so a cold model load is not cut
  at the generic `/api/` 60s limit.
- `AI_CHECK_TIMEOUT_SECONDS` (default 120, max 170) for the connection check; `AI_TIMEOUT_SECONDS` capped at 170.
- Form check with an address and empty model lists models (`choose_model`) instead of `not_configured`.
- Ollama model picker: completion capability filter, parameter-size labels, “other name” entry.
- Ollama requests send `think: false`; `<think>…</think>` blocks are stripped from replies.
- Slow-load hint after 5 seconds; 502/503/504 mapped to a clear “model may still be loading” message.
- RTL layout: label above field, hint under it, full address on its own line; settings source wording with `<bdi>`.

## [0.17.1] - 2026-12-04


AI setup from Settings: connect Ollama on the LAN or a cloud provider without editing `.env`.

### Added

- Settings → About → AI assistant: instance owners configure a local Ollama URL or an external
  provider (OpenRouter / OpenAI / Anthropic / other), list models, check connection, and save.
  UI settings override `.env`; **Reset to .env** clears them. API key stored encrypted
  (`ai-api-key` context); responses show last 4 characters only.
- `GET`/`PUT /api/v1/ai/settings`, `POST /api/v1/ai/models`, form-based `POST /api/v1/ai/check`,
  reset and remove-key; audit `ai.settings_saved` / `ai.settings_reset` / `ai.key_removed`.

### Security

- SSRF guard on AI URLs with `allow_private=True` for LAN Ollama; still blocks link-local, metadata,
  multicast, and compose service hostnames (`db`, `api`, `web`, `backup`, `worker`). Cloud providers
  require HTTPS and known hosts (or any public HTTPS host for “other”). Password step-up when saving
  a key; MFA required for all mutations.
- Restore from an older backup: wipe `public` before `pg_restore --clean` so newer tables (e.g.
  `ai_settings`) cannot block dropping `users` constraints.

## [0.17.0] - 2026-12-04

AI foundation: connection check for Ollama, bring-your-own-key cloud providers, and release-latest guards.

### Added

- AI connection check for Ollama: classified errors, Settings → About card, startup probe, and
  `GET`/`POST /api/v1/ai/check` (owner, once per 10 seconds per workspace).
- External AI providers via `AI_PROVIDER` (`ollama`, `openrouter`, `openai`, `anthropic`): provider-shaped
  `/chat/completions` requests through `build_request()`, documented cloud defaults, billing/privacy
  warning when a cloud provider is on. Anthropic uses the OpenAI-compat endpoint (optional workspace
  header); native Messages API is out of scope.
- Release workflow: create the GitHub Release with `make_latest: true`, then fail if
  `releases/latest` is not this `v*.*.*` product tag. Agents must not create non-product releases
  (e.g. for screenshots).

## [0.16.0] - 2026-12-03

Fixes and maintenance: workspace switcher, release safety, nightly restore from the UI, and SSH-signed
release tags.

### Added

- Workspace switcher in the sidebar when a user belongs to more than one workspace; choice stored in
  `ui_prefs.workspace_id` (and optional `?ws=` in the URL).
- Release safety: CI on `main` fails when a dated CHANGELOG version has no matching git tag (except the bump
  commit itself); weekly dependency audit workflow; About says when this build is newer than the latest
  published release; release checklist in `docs/RELEASE.md`.
- SSH-signed release tags: `.github/allowed_signers`, Release workflow `git verify-tag`, and docs for owner
  signing and operator `-VerifyTag` / `--verify-tag`.
- Settings: instance owners can restore from a nightly backup set already on this computer (plain or
  encrypted with the backup-folder passphrase), reusing the in-app restore pipeline.

### Fixed

- `update.ps1` soft docker probes use `Get-NativeOutput` so Windows PowerShell 5.1 no longer aborts on redirected
  stderr during version detection, health wait, or reading `latest.json`.

## [0.15.1] - 2026-12-03

### Fixed

- Back up now could start a backup every 30 seconds until the trigger file was removed; it now runs once and at
  most every 10 minutes. The cooldown is checked before password and MFA so a repeat request does not burn a
  code or lockout count.
- Instance-owner backup actions no longer fail because of a workspace that has no members; the 403 response and
  Settings UI list the workspaces the user does not own.
- Update scripts warn when `HEARDLOOP_TOKEN_KEY` is set in the shell (it overrides `.env` and usually causes
  `TokenKeyMismatchError`). The value is never printed.

## [0.15.0] - 2026-12-02

Backup download, restore from file, and settings export/import in the web UI, so an owner who never opens a
terminal can move or recover an installation.

### Security

- Settings export strips the query string and fragment from the webhook URL (they often hold a token) and marks
  `query_removed` so import can warn that the URL must be completed by hand.
- Full backup download and restore require the account password and a two-step code (same lockout as sign-in). The
  `.hlbackup` file is always encrypted with a password chosen at download time; that password is never stored.

### Added

- Settings: owners can export and import workspace settings (templates, hashtags, audiences, appearance and
  webhook URL) as a JSON file. Merge only; secrets are never exported.
- Settings: instance owners can download an encrypted full backup (`.hlbackup`) and start a nightly-style backup
  from the UI (Back up now), without the terminal.
- Settings: instance owners can restore the whole installation from a `.hlbackup` file in the UI. The file is
  uploaded, fully verified (password, checksums, `pg_restore --list`, newer-version check), and applied after the
  account password, a two-step code and a typed confirmation. The app pauses (503 `maintenance`) while a safety
  copy is saved and the database and media are replaced; a failure puts the safety copy back. A backup from an
  installation with another `HEARDLOOP_TOKEN_KEY` is converted to this installation's key; recovery codes are
  deleted and their owners are notified (`security.recovery_codes_reset`). New setting `BACKUP_UPLOAD_MAX_MB`
  (default 4096). `scripts/restore` now also clears a leftover maintenance flag.

## [0.14.1] - 2026-12-02

### Fixed

- Update script: untracked files no longer block an update; only changes to tracked files do.
- Update script on Windows PowerShell 5.1: warnings that docker or git print on stderr no longer stop the update.

## [0.14.0] - 2026-12-01

Long screens made shorter and easier to scan, one way to clear lists, and in-app dialogs. From a UX review of
every screen in a browser. Also the first published release of the 0.13.0 changes below.

### Security

- Backend: opentelemetry-api 1.45.2 (CVE-2026-126360) (#124).

### Added

- One way to clear lists: a "Clear…" panel (older than a date / everything) and row checkboxes with a bar for the
  picked rows, used by the activity log, notifications and the webhook delivery log.
- Notifications can be cleared (picked ones, all, or older than a date). Cleared notifications are hidden, not
  deleted, so reminders are not sent again (migration 0020, `notifications.dismissed_at`).
- Webhook delivery log can be cleared by owners; queued deliveries stay.
- Posts: search and a status filter; the editor and the post list are tabs, published posts show the newest five.
- Campaigns: the selected campaign is in the address (`?campaign=`); a campaign past its end date offers
  "Mark as completed". The list groups open and finished campaigns (finished: newest five), with a search once
  there are more than five; a campaign shows its posts and its details as two tabs.
- A screen that fails to render shows a message with a reload button instead of a blank page.

### Changed

- Reports: sections show five rows with "Show all"; the strongest posts are a table; weekday and hour are
  tables with a column per audience; posts without metrics fold away.
- In-app dialogs replace the browser's confirm and prompt boxes (themed, right-to-left, multi-line comments).
- The sidebar stays in view while scrolling and no longer shifts between short and long screens.
- Notifications are grouped (new, earlier, older than 30 days).
- Campaigns and templates open on the list; the form appears after "New" or picking an item.
- Date fields use a line icon for the picker; filters say "Reset filters".

### Fixed

- Broken character at the end of a cut post preview; hashtags and English names shown in the right order and
  cut at their end in right-to-left screens.
- Table cells with dates, codes and time zones line up under their headings in right-to-left tables.
- Leaving Appearance without saving drops the preview; the post text field has a real label; the measurement
  delete button and the colour swatches have names for screen readers.

## [0.13.0] - 2026-11-03

Not published as a separate release (its release build failed on a dependency advisory); these changes ship in 0.14.0.

Release readiness: fixes from a pre-launch review of accessibility (WCAG 2.1 AA / IS 5568), privacy, mobile,
performance, links and security, checked again in a browser (axe-core, every screen at 360/390/768 px).

### Added

- Privacy notice and accessibility statement templates for operators: `docs/PRIVACY.md`,
  `docs/ACCESSIBILITY.md` and Hebrew versions. `PRIVACY_URL` / `ACCESSIBILITY_URL` point to your own pages;
  the sign-in page and the menu link them (default: the templates).
- Install guide section 14, "Running on a server": production mode, HTTPS, HSTS raised step by step, trusted
  proxy for the real client address. Backup advice: `BACKUP_PASSPHRASE` and a `BACKUP_DIR` outside the
  Heardloop folder.
- Settings -> About warns owners about unsafe settings: `APP_ENV=development` on a non-local address, and an
  AI key sent over plain http to another machine (also logged at start-up).
- The AI assistant shows where the text is sent (host of `AI_BASE_URL`).
- A person whose existing account is added to a workspace gets a security notice (in-app, and e-mail when on).
- "Page not found" screen for unknown addresses; hidden and file-like paths that do not exist return 404.
- `robots.txt`, `X-Robots-Tag: noindex` and a favicon.
- `npm run test:contrast` (in CI): every accent and status colour reaches 4.5:1 in both themes.

### Changed

- `AUDIT_IP_RETENTION_DAYS` defaults to 90 (was 0 = keep). Installs that set it keep their value.
- nginx gzips JavaScript, CSS and SVG; screens other than the calendar load on demand (first download
  503 KB -> 346 KB, 110 KB compressed).
- CI tests the backend on Python 3.14, the version in the production image; the CI database image is pinned
  by digest.
- Backend: asyncpg 0.31.0 → 0.32.0 (#103).
- Backend: FastAPI 0.143.2 → 0.162.0 (#104).
- Install and update docs are separate; no placeholder in the checkout command (#110).

### Fixed

- Accessibility: visible labels on the password, two-step and add-member fields; readable accent and status
  colours in dark mode; release notes open as a real modal dialog (focus, Escape) with a themed background;
  links in banners and days outside the month meet contrast; touch targets of at least 24 px (44 px on touch
  screens).
- Phones: no sideways scrolling on Posts, Campaigns, Reports and Settings; wide tables scroll inside their own
  box; fields use 16 px text so iOS does not zoom.
- Importing a post from its LinkedIn link says when the campaign or audience could not be set.
- "How to update" (About, banner, e-mail) links to INSTALL `#update` in English and Hebrew (#113).

### Security

- AI assistant: the post is fenced with a random tag per request, so text containing `>>>` cannot close the
  block and pose as instructions.

## [0.12.1] - 2026-11-01

### Changed

- Dependabot: `cooldown.default-days: 7` on every updates entry (#100).
- Frontend nginx base image bump (#71).
- CI: `astral-sh/setup-uv` bump (#72).
- Frontend: Vite bump (#73).
- Backend patches: SQLAlchemy 2.1.6 and Alembic 1.20.1 (#101).

## [0.12.0] - 2026-10-31

### Added

- One-command installers: `scripts/install.sh` (Linux, macOS) and `scripts/install.ps1` (Windows). They install Git and Docker when missing, clone the newest release, create `.env` with random secrets, ask for the LinkedIn app keys, start the stack, wait until it is healthy and create the owner account. Optional local Ollama for the AI assistant (`--with-ai` / `-WithAi`). Safe to run again.
- `scripts/new-env.sh`, the Linux/macOS twin of `scripts/new-env.ps1`.
- CI installer smoke: `installer-smoke` runs `install.sh` twice on Ubuntu and checks `/api/v1/health`; `installer-ps1-parse` parse-checks `install.ps1` under Windows PowerShell 5.1 and PowerShell 7.
- `docs/ROADMAP.md`: planned improvements, known report issues and their order.

### Changed

- README quick start leads with the installers and shows the manual steps for every system; the feature list includes importing a post from its LinkedIn link; the roadmap section no longer lists two "Phase 5" entries.
- The install guides (English and Hebrew) point to the installers and to `scripts/new-env.sh`.
- Reports weekday, hour, media and audience bars share one Engagement rate / Impressions switch (remembered in the browser). Empty buckets show a dash; bars with fewer than 3 posts are marked as too few to compare.

### Fixed

- Report bars no longer show `0.0%` for weekdays (and other buckets) with no posts.
- Snippet cuts in Reports, Approvals, Campaigns and link-card titles no longer split a Unicode bold/italic letter in half.

## [0.11.0] - 2026-10-24

### Added

- Import from LinkedIn (#66): bring in a post you published directly on LinkedIn from its address plus its analytics export (Posts -> Import from LinkedIn). The file must belong to the post in the address; since only a post's author can export its analytics, only your own posts come in. Choose account, campaign and audience in the same step. Nothing is fetched from LinkedIn and the file is not kept.

### Fixed

- Imported posts whose LinkedIn id is a `ugcPost` were saved as `share`, so "Open on LinkedIn" could lead nowhere. New imports keep the right kind, and re-importing an older post corrects it.

## [0.10.0] - 2026-10-23

### Added

- Audiences (#59): the markets you write for, each with its own time zone and weekend (Settings -> Workspace, with presets). A post uses its own audience, or its campaign's, or none. Owners manage them; members can read them. Deleting one that posts or campaigns still use is refused.
- Reports and best-time suggestions follow the audience (#59). Charts and suggestions use that audience's clock and weekend, and audiences are shown side by side instead of averaged. The CSV export adds `audience`, `time_zone`, `published_local`, `weekend` and `measured_age_days`.
- Measurement window (#59): each post is represented by the measurement closest to a chosen age (7, 14 or 30 days, or the latest). Posts younger than the window are marked preliminary. A measurement taken much earlier or later is marked far from the window.
- Optional AI writing assistant in the post editor (#11): improve, shorten, stronger opening, fix spelling, suggest hashtags, translate to English or Hebrew, optional tone. Works with any OpenAI-compatible server; off unless `AI_BASE_URL` and `AI_MODEL` are set. Suggestions only: nothing changes until you replace or insert, and nothing is stored.
- Best-time suggestions next to the scheduling field (#11), from your own metrics: the weekday and hour with the best engagement rate.
- Signed-in devices (#55): see where you are signed in and sign out one device or all the others (Settings -> Sign-in & security).
- `AUDIT_IP_RETENTION_DAYS` (#55): optional age-based clearing of IP addresses in the activity log. The entries stay.
- Update scripts: optional signed-tag check (`-VerifyTag` / `--verify-tag` / `HEARDLOOP_VERIFY_TAG=1`) (#55).
- Webhook settings warn about plain `http://` to a public address (#55).
- Base images pinned by digest (Dependabot keeps them current) (#55).

### Changed

- Reports default to the 7-day measurement window instead of the latest measurement (#59). Choose "Latest measurement" for the previous view, so numbers can differ from v0.9.x.
- Weekday and hour charts are split per audience, each titled with its time zone (#59). A toggle switches to the workspace clock (the hour the post went out here).
- Best-time suggestions are per audience and in that audience's time zone; choosing one fills the picker in the workspace time zone (#59).
- CI runners are pinned to Ubuntu 24.04, and the browser install in CI has a timeout (#61).

### Security

- Signed-in devices (#55): list your own sessions and sign out one or all others (Settings -> Sign-in & security).
- Notices to the person when the password changes, two-step verification is turned on or off, recovery codes are regenerated, or devices are signed out (in-app, and e-mail when on).
- Common or easily guessed passwords are refused (bundled offline list plus padding, repetition and sequence checks).
- New recovery codes have 80 bits (`xxxx-xxxx-xxxx-xxxx`); existing codes keep working.
- Password change and the two-step setup/disable/recovery-code endpoints return 423 while the account is locked.
- Follow-up review against OWASP ASVS 4.0.3 L1-2 (#14).
- Activity log: sign-in events (and their IP addresses) are shown and purged only for members whose only workspace this is, so adding someone from another workspace no longer exposes or erases their sign-in history.
- Manual retry of a failed post (`schedule` / `publish-now`) needs an approved version when approval is required.
- Analytics import: cells beyond column XFD and sheets over 200 000 expanded cells are refused; DOCTYPE/entity declarations are refused by the XML parser in any encoding (UTF-16 no longer slips past).
- Anonymising a member also clears the IP addresses in their activity-log rows.
- Reviewer comments refuse control characters (line feeds allowed).
- Public `/api/v1/meta` no longer returns the version; `/version` decides "owner" correctly for people in several workspaces.
- Media responses: `Cache-Control: private, no-cache`.
- `scripts/backup-now.sh` only does arithmetic on numeric manifest values.
- Containers: `db` gets `no-new-privileges` and a PID limit, `web` a read-only root; nginx sends `Permissions-Policy` and logs paths without query strings.
- CI: release checkout does not keep credentials; Dependabot also watches `src/backup` and the compose file images.
- Webhooks and link previews pin the vetted IP address (#55): the name is resolved and checked at connect time and only a checked address is dialled, so DNS rebinding cannot make the server call a private or internal address.

## [0.9.6] - 2026-10-19

### Fixed

- Update check: `POST /version/check` no longer 500s (`MissingGreenlet` after rollback); About shows honest states (`newer` / `current` / `error` / `never` / `disabled`) and never claims "latest" after a failed check; banner still uses the last successful newer release.
- Optional `EXTRA_CA_CERT_FILE` for TLS-inspecting networks (update check only).

### Changed

- New workspaces default to time zone `UTC`; `create_owner` accepts optional `--time-zone` (IANA; otherwise host local if detectable, else UTC).

### Documentation

- Docs review: Python 3.14 badges/tables, README gallery and documentation map, GUIDE screenshot embeds, INSTALL LinkedIn Page wording (en/he), GitHub issue/PR templates, asset and markdown-link CI checks.
- INSTALL troubleshooting (en/he): organisation CA mount for the update check.

## [0.9.5] - 2026-10-19

### Documentation

- Fresh README / GUIDE screenshots from the demo stack (normal text size, English, light theme).
- Demo seed enrolls owner TOTP with a fixed development secret; screenshot script dismisses the update banner after `update-banner.png`.

## [0.9.4] - 2026-10-19

### Fixed

- `react-dom` matches `react` (19.3.1); CI checks the pair and smokes the login form so a blank page cannot ship again.
- README status matches what is shipped (metrics/reports/backups/templates done; optional AI open; company pages later).

### Changed

- Backend image Python `3.13-slim` → `3.14-slim` (`requires-python` allows 3.14; image venv uses system Python).
- Frontend nginx image `nginxinc/nginx-unprivileged` `1.28-alpine` → `1.31-alpine`.
- Dependabot: one weekly minor/patch PR per ecosystem; `react` / `react-dom` / `@types/react*` always move together; majors stay separate.

### Documentation

- Note on LinkedIn's API Terms of Use (section 3.1) and scheduled publishing (README, INSTALL en/he, GUIDE, Accounts).
- CI full-stack smoke: build real images, health through the web port, login page in Chromium.

## [0.9.3] - 2026-10-19

### Fixed

- Text size setting now applies to form controls; meta text uses a readable scale (nothing below 0.8125rem); "very large" is 21px; chart labels match page text; About shows one consistent version and hides unknown build SHAs.

## [0.9.2] - 2026-10-19

### Fixed

- `scripts/update.ps1` / `update.sh` compare the **running** API version (image label, then
  `app_version()`), not only `VERSION` on disk, so a checkout that is ahead of the containers still
  rebuilds. Backend images carry `org.opencontainers.image.version` / `.revision` labels.

## [0.9.1] - 2026-10-18

### Added

- Dev-only `HEARDLOOP_VERSION_OVERRIDE` (when `APP_ENV=development`) for throwaway update-check tests.

### Fixed

- `scripts/update.ps1` accepts `-DryRun` (alias of `-WhatIf`) and prints `already up to date` when current equals target.
- About tab copy: "You are on the latest version (vX.Y.Z)" after a successful check with nothing newer.

## [0.9.0] - 2026-10-18

### Added

- Installation guides in English and Hebrew, plus an n8n example workflow for webhooks.
- Application version from a single `VERSION` file, shown in the sidebar and Settings -> About.
- Optional notice when a newer GitHub release is available (in-app, webhook, e-mail); updates are
  installed on the host with `scripts/update.ps1` / `scripts/update.sh`, never from the web UI.
- GitHub Release workflow on `v*.*.*` tags, driven by this changelog.
- Post templates and version history (restore a previous draft).
- Scheduled backups with verified restore, and a Backups status card for owners.
- Clearer publish failures and a reconnect prompt when a LinkedIn account needs attention.
- Manual LinkedIn analytics import, reports, CSV export and weekly digest.
- Security hardening across sessions, CSRF, webhooks and input validation.

### Changed

- Settings gains an About tab with documentation links and an owner-only update check.

