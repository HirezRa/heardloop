# Heardloop user guide

Heardloop is a self-hosted workspace for planning, approving, scheduling and publishing LinkedIn posts.
This guide walks through everyday use. Installation is in [INSTALL.md](INSTALL.md)
([Hebrew](he/INSTALL.md)); design decisions are in [SPEC.md](SPEC.md).

## 1. First sign-in

1. The owner account is created once with `create_owner` (see [INSTALL §7](INSTALL.md#7-create-the-owner-account)). There is no public sign-up.
2. Sign in at `http://localhost:8380`. Owners must turn on **two-step verification** before they can manage
   members, settings, LinkedIn accounts or the activity log: Settings → Sign-in & security → scan the QR code
   with an authenticator app, enter the code, and **store the recovery codes** somewhere safe.
3. Connect a LinkedIn profile: Accounts → Connect. LinkedIn asks for permission once; the connection lasts about
   60 days and Heardloop reminds owners a week before it expires.

## 2. Roles

| Role | Can |
| --- | --- |
| Viewer | Read everything in the workspace |
| Editor | Write posts, upload media, manage campaigns and hashtags |
| Approver | Everything an editor can, plus approve or send back posts |
| Owner | Everything, plus members, settings, LinkedIn accounts, webhook, activity log (two-step verification required) |

## 3. Writing a post

Posts → **New post**.

- **Account**: the LinkedIn profile that will publish.
- **Campaign** (optional): groups the post with others; changing it never resets a post's approval.
- **Audience** (optional, below Campaign): the market this post is written for. Leave it empty to use the campaign's audience, or none when the campaign has none either. Each audience's code is shown as a badge. Changing it never resets approval, and it is allowed on a published post: it only changes how the post is reported. When the workspace has no audiences, the field is disabled and offers a **Set up audiences** link.
- **Text**: plain text, exactly what LinkedIn receives. The toolbar offers:
  - *Bold, italic, script, monospace*: these swap Latin letters and digits for look-alike Unicode characters.
    LinkedIn has no real formatting, so this is the only way. Hebrew and other scripts have no such characters
    and stay as they are. Use it for a heading or a phrase: screen readers spell styled text letter by letter
    and search does not match it. The editor warns when more than a fifth of the text is styled.
  - Underline and strikethrough (combining marks; some phones show them unevenly).
  - Bullets, numbering, quote, separator line, blank line, emoji.
  - **Link**: LinkedIn cannot attach a link to a word. The button inserts the address after the selected text;
    LinkedIn turns the address into a clickable link.
  - **RLM** (Hebrew): fixes a line that starts with a number or a Latin word.
  - **Tx** removes all formatting from the selection (or the whole post).
- **Counter**: characters as LinkedIn counts them (limit 3,000). Styled letters count double on some platforms;
  the number in brackets is the conservative figure.
- **Hashtags**: the ones already in the post are counted against LinkedIn's guidance of 3–5. Click a saved or
  recently used tag to add or remove it; save new tags to the workspace library.
- **AI assistant** (optional, only when the owner set it up, see [INSTALL section 13](INSTALL.md#13-optional-ai-writing-assistant)):
  improve, shorten, stronger opening, fix spelling, suggest hashtags, or translate to English or Hebrew, with an
  optional tone. It works on the selected text, or on the whole post when nothing is selected. The answer is a
  suggestion: **Replace**, **Insert below** or **Discard**. Suggested hashtags are added with a click. The text is
  sent to the AI server the owner configured; nothing is stored.
- **Image or video**: one PNG/JPEG/GIF up to 5 MB, or one MP4 (75 KB–200 MB, 3 s–30 min). Videos are uploaded
  to LinkedIn in the background when the post goes out and may take a few minutes to process.
- **Link card**: paste an address and **Add link**; the title and description are fetched from the page and can
  be edited. The post image becomes the card thumbnail. A post is either a video or a link card, not both.
- **Preview**: the card on the right shows the post as LinkedIn renders it, including the "see more" cut.
  **Open full preview** shows it at desktop or phone width.
- **From template** (new posts only): pick a workspace template; built-in placeholders are filled, and any
  custom ones stay highlighted until you replace them. Save is refused in the browser while any remain.
- **History**: next to the version count, open the history panel to compare an older version (word-level
  diff) and restore it when the post is editable. Restore creates a new version; scheduled posts must be
  unscheduled first. At most 200 newest versions are listed (older ones stay in the database).

![Version history with word-level diff](assets/screenshots/post-history.png)

- **Save as template**: on an existing post, copy the current text and link card into a new template
  (media is not copied).

![Post editor with LinkedIn-style preview](assets/screenshots/posts-editor.png)

Every save creates a version. Editing a post that was already approved or scheduled sends it back to draft.

## 4. Approval and scheduling

![Post list with a post waiting for approval](assets/screenshots/posts-list.png)

The life cycle is: Draft → Waiting for approval → Approved → Scheduled → Publishing → Published (or Failed).

- When the workspace requires approval (Settings → Workspace), editors **submit** a post; approvers and owners
  **approve** or **send back** with a comment, from the post itself or from the **Approvals** queue.

![Approvals queue](assets/screenshots/approvals.png)

- **Schedule** a post for a date and time in the workspace time zone, or **Publish now**. The worker publishes
  within about 15 seconds of the time and never publishes a post twice: if the outcome is unknown (for example a
  network failure mid-call), the post is marked failed and you are asked to check LinkedIn before retrying.
  LinkedIn's API terms restrict automated posting; see [LinkedIn's terms](../README.md#linkedins-terms) in the
  README for how Heardloop's scheduled publishing relates to them.
- **Best times** next to the scheduling field: up to three weekday and hour slots for this post's audience, in
  that audience's time zone, taken from your own metrics (last 180 days). A click fills the picker with the next
  such time, converted to the workspace time zone. A note next to the field says what that moment is for the
  audience, for example "For the audience that is 09:00 (America/New_York)". Posts with no audience get
  suggestions from other posts that have none. They appear once at least five posts have numbers and a slot has
  two posts; no AI is involved.
- The **Calendar** shows scheduled and published posts by month or week. Drag a scheduled post to another day to
  move it (same time of day).

![Calendar month with scheduled posts](assets/screenshots/calendar.png)

**When a post fails:** you get a notification with a plain-language reason; the activity log records the outcome
(system actor); and if the LinkedIn account must be reconnected, Accounts shows an amber banner. After you
reconnect, Accounts can offer to reschedule the failed posts for that account (about one minute ahead).

## 5. Campaigns

Campaigns → **New campaign**: name, goal, dates, tags and a colour. **Audience (market)** is the audience the
campaign's posts inherit when a post does not set its own. **Audience notes** is free text (who you are writing
for) and is separate from the market. The colour marks the campaign's posts in the calendar. Each campaign shows
how many posts it has in each status. Archived campaigns are hidden by default and accept no new posts; a
campaign with posts cannot be deleted, archive it instead.

![Campaigns](assets/screenshots/campaigns.png)

## 5a. Templates

Templates → **New template**: a reusable starting point for posts (text, link card, tags, optional campaign).
No media. In the body you can use placeholders:

| Placeholder | Filled when you use the template |
| --- | --- |
| `{{name}}` | Your display name |
| `{{date}}` | Today's date in the workspace time zone (ISO; the editor formats it for you) |
| `{{campaign}}` | The template's campaign name, or empty |
| `{{link}}` | The template's link URL, or empty |
| `{{custom_word}}` | Left as-is; listed so you can replace it in the post editor |

Using a template does not create a post: it prefills a new draft. Templates that have been used cannot be
deleted (archive them instead). Names are unique among active templates in the workspace.

![Templates](assets/screenshots/templates.png)

## 6. Metrics and reports

![Reports](assets/screenshots/reports.png)

LinkedIn does not give this app read access to your post analytics, so numbers are entered by hand, and it takes
a minute per post: open a published post in Heardloop, click **Add measurement** under the preview, copy the
numbers from the post's analytics on LinkedIn (impressions, reactions, comments, reposts, clicks, saves, and your
follower count that day) and save. Add a new measurement whenever you check again, for example after a day, a
week and a month. Reports use the measurement closest to 7 days after publishing, so posts are compared at the
same age. The selector offers 7, 14 or 30 days, or **Latest measurement**. **preliminary** means the post is
younger than the window and its numbers will still grow. **far from the window** (with a warning mark) means the
post is old enough, but the measurement used was taken much earlier or later than the window. The history still
shows how the post grew.

Typing is not the only way: LinkedIn lets you export a post's analytics as an `.xlsx` file (open the post on
LinkedIn, then **Analytics**, then **Export**). Heardloop reads the numbers from that file, and the file itself is
not kept. Two ways to import it:

- **From the post**: under the preview of a published post click **Import LinkedIn export**, optionally set the day
  the numbers were captured, and choose the file. The measurement is added to the history with its source shown as
  "LinkedIn export", together with members reached, profile viewers, followers gained, sends and an expandable
  **Audience** block (the top three values per category and the top job title, location and industry).
- **In bulk from Reports**: click **Import exports** and drop one or several files. Each file is matched to its post
  by the post id inside the file (the number in the file name is not the post id) and the result of every file is
  listed.

LinkedIn offers two file layouts; both are understood. The publish time in the first layout is UTC, in the second
it is local time, which Heardloop reads in your workspace time zone. Importing the same file again for the same
day is skipped ("already imported").

If the export belongs to a post that was not published through Heardloop, you are asked whether to import it as a
new post. Choose the LinkedIn account that published it and, if you like, paste the post text (the file has none);
the post is created as already published, marked **imported** in the post list, and counts in every report.
A post created without text shows "Text not available - paste it from LinkedIn"; open it and paste the original
text, then save. The post stays published (nothing is sent to LinkedIn); only its text and campaign can be changed.

**A post you published directly on LinkedIn** can be brought in from its address: Posts → **Import from
LinkedIn**. Open the post on LinkedIn and copy the address from the browser bar (a short `lnkd.in` link does not
work: open it first), then under the post click **View analytics → Export → Confirm** and choose that file
without renaming it. Heardloop checks that the file belongs to the post in the address; because LinkedIn lets
only the author export a post's analytics, only your own posts can come in this way. Pick the account, and
optionally a campaign and an audience, and paste the text (LinkedIn does not let apps read it; you can also add it
later). The post is created as published with its numbers, and **Open on LinkedIn** goes to the post itself.
If the post is already in Heardloop, the numbers are added to it instead. Nothing is fetched from LinkedIn and the
file is not kept.

**Reports** shows a period (30/90/180/365 days or custom), optionally one campaign and one audience: totals, a
week-by-week trend, the strongest posts, and how posts perform by campaign and by media type. The **By audience**
card lines markets up side by side and never averages them, because reach differs between markets. Weekday and
hour charts are split per audience, each titled with its time zone. **Times by** switches between **Audience's
clock** (when the readers saw the post) and **Workspace clock** (when it went out from here). Weekend days are
marked for each audience. Posts published without metrics are listed so you can fill them in. **Export CSV**
gives one row per post, including the columns `audience`, `time_zone`, `published_local`, `weekend` and
`measured_age_days`.

### Several markets: reading the reports

A post published at 16:35 Israel time for the US East audience shows at 09:00 under "US-E · America/New_York"
on the audience's clock, and at 16:00 on the workspace clock. Same post, two questions: when its readers saw it,
and when it left here.

Every Monday morning the **weekly digest** (in-app and by e-mail where enabled) sums up last week: published,
scheduled this week, waiting for approval, the strongest recent post and how many posts still need metrics.
Owners can switch it off in Settings → Workspace.

## 7. Notifications

The bell shows unread notifications: a post waiting for your approval, your post approved or sent back (with the
comment), published, or failed, a LinkedIn connection about to expire or that needs reconnecting, and (for owners)
an overdue or failed backup. Each person can also receive them by
e-mail (Settings → Notifications, when the server has SMTP configured).

Owners can send every event to a **webhook** (Settings → Webhook) for n8n, Zapier or their own service. Each call
is signed; see [WEBHOOKS.md](WEBHOOKS.md) for the payload and how to verify the signature.

![Webhook settings](assets/screenshots/settings-webhook.png)

## 8. Settings

- **Appearance** (per person): language, light/dark theme, text size, accent colour, date and time format.

![Appearance settings](assets/screenshots/settings-appearance.png)
- **Sign-in & security**: two-step verification and recovery codes, change your password (the new one must
  differ from the current one and must not be a common or easily guessed password), and **Signed-in devices**:
  where you are signed in, with **Sign out** per device or **Sign out all other devices**. You get a notice
  (and an e-mail if it is on) when your password, two-step verification or recovery codes change, or when devices
  are signed out.
- **Workspace**: name, time zone, whether posts need approval, weekly digest on/off. The **Audiences** card is
  the list of markets you write for. Owners add and edit them; members can read them. Start from a preset, or
  enter a code, a name, a time zone and weekend days (up to 3). One audience can be the default: it is
  preselected for new posts, and its weekend is the one shaded in reports when no audience is filtered. Deleting
  an audience is refused while posts or campaigns still use it.

![Audiences on the workspace settings](assets/screenshots/settings-workspace.png)
- **Members**: add people with an initial password they must change (they get no e-mail notifications until they
  switch them on), set roles, remove people. **Deactivate and anonymise** (owners, confirmed with a two-step code)
  closes a member's account for good: the name becomes "Former member", sign-in, sessions, notifications and
  stored connections are removed, and the activity log keeps showing what they did under that name.
- **AI assistant** (owners): connect a local Ollama server or an external provider and choose a model (see
  [INSTALL section 13](INSTALL.md#13-optional-ai-writing-assistant)).
- **Webhook** (owners): outgoing events. Names of people and accounts are sent only when "Include the post text"
  is on. A plain `http://` address on the internet shows a warning (the payload would travel unencrypted);
  `http://` to n8n on your own network is fine.
- **Backup & restore** (owners): status, back up now, download, restore, and export/import workspace settings
  (see section 10).
- **Activity log** (owners): who did what and when, with filters by type, person, date and free text. Owners
  can clear the log (all, or entries older than a date) after re-entering their password. Wrong passwords there
  count toward the same sign-in lockout (5 failures lock the account for 15 minutes) and are logged; the
  clearing itself is recorded.
- **About**: the running version, build id, licence (MIT), links to the install guide, this guide, webhooks and
  the n8n example (Hebrew links when the UI is Hebrew). Owners also see whether a newer release is available
  and can run **Check now**. The app never installs updates itself.

## 9. Good to know

- All times are stored in UTC and shown in the workspace time zone; times that do not exist or happen twice on a
  clock-change day are rejected when scheduling.
- A recovery code is used up only when it signs you in (or disables two-step verification); a request that fails
  for another reason leaves it valid.
- Expired sign-in sessions are cleaned up hourly. Uploads that no post uses are deleted after 24 hours, together
  with stray files on the media volume, so attach an upload to a post the same day.
- Names, goals, audiences and notes cannot contain control characters (line breaks are fine only in goals,
  audiences and notes).
- The API is not published on the host: everything goes through the web address (see the
  [README Development](../README.md#development) section for the override, and
  [Exposing Heardloop beyond localhost](../README.md#exposing-heardloop-beyond-localhost)).
- Secrets (database password, encryption key, LinkedIn app, SMTP) live only in `.env`. Back up
  `HEARDLOOP_TOKEN_KEY`: without it the stored LinkedIn tokens and two-step secrets cannot be read.
  If the LinkedIn connection shows "needs reconnecting" right after a restart, check that
  `HEARDLOOP_TOKEN_KEY` in `.env` did not change (the server refuses to start on a mismatch).
- Heardloop uses only LinkedIn's official API and never scrapes LinkedIn. It is not affiliated with LinkedIn.

## 10. Backups and restore

Most owners never need the terminal. Open **Settings → Backup & restore**.

**In the app (recommended)**

- **Status.** When the last nightly backup finished, its size, whether it is encrypted, and a colour.
  **Green**: succeeded less than 36 hours ago. **Amber**: 36 hours old or older. **Red**: the last run failed
  (reason shown). Owners get one notification a day while it stays amber or red.
- **Back up now.** Starts the same nightly backup into the backup folder on this machine. Only a user who owns
  **every** workspace, with two-step verification on. At most once every ten minutes.
  If you used **Back up now** on **v0.15.0**, after updating check `BACKUP_DIR` for many sets from that day and
  delete the extras. To stop the loop on v0.15.0 without updating:
  `docker compose exec api rm -f /data/staging/run-backup-now`.
- **Download full backup.** Creates one encrypted `.hlbackup` file (database, media, settings and
  `HEARDLOOP_TOKEN_KEY`) protected by a password you choose. Without that password the file cannot be opened.
  Keep the file and the password safe and separate. Account password + two-step code are required to start.
- **Restore from a `.hlbackup` file.** Upload → check with the file password → confirm with account password,
  two-step code and the confirmation word. The app pauses (503 `maintenance`), saves a safety copy, then replaces
  the database and media. Everyone is signed out; sign in with an account from the file. A file from a **newer**
  Heardloop is refused until you update; an older file is upgraded. If the file's key differs from this
  installation, LinkedIn / webhook / two-step secrets are converted; recovery codes are deleted and owners are
  notified. Upload size: `BACKUP_UPLOAD_MAX_MB` (default 4096).
- **Export / import settings.** Workspace settings only (templates, hashtags, audiences, appearance, webhook URL
  without secrets), as JSON, for any workspace owner.

Nightly backups on this computer remain the safety net. A `.hlbackup` is for moving or recovering the whole
instance (including onto another computer). Do not store the file password in the same place as the file.

![Backups card](assets/screenshots/settings-backups.png)

### Advanced: nightly sets and scripts

Every night the `backup` service writes a verified copy of the database and the media files to a folder on the
machine. Nothing to switch on: it starts with the stack.

**What is backed up:** the database (posts, versions, campaigns, metrics, members, settings, activity log) and the
media volume. **Not `.env`.** Keep your own copy of `.env` (at least `HEARDLOOP_TOKEN_KEY`) somewhere safe, away
from the backup folder. A full `.hlbackup` from the app *does* include the key inside the encrypted file; nightly
sets do not.

| Setting (in `.env`) | Default | Meaning |
| --- | --- | --- |
| `BACKUP_DIR` | `./backups` | Folder for the nightly sets (next to `docker-compose.yml`, git-ignored) |
| `BACKUP_HOUR_UTC` | `01` | Hour of the nightly run, in UTC |
| `BACKUP_KEEP_DAYS` | `30` | Sets older than this are deleted... |
| `BACKUP_KEEP_MIN` | `7` | ...but this many successful sets always stay |
| `BACKUP_PASSPHRASE` | empty | Optional encryption for nightly sets (AES-256, PBKDF2) |
| `BACKUP_UPLOAD_MAX_MB` | `4096` | Max size for an in-app restore upload |

Each run makes one **set** named `heardloop-YYYYMMDDTHHMMSSZ` (`.dump`, media archive, checksums, `latest.json`).
On Linux the backup user (uid 70) must own `BACKUP_DIR`. Those files are private to that user.

**Back up now (script):** `scripts/backup-now.ps1` / `.sh` — same as the in-app button, from the host.

**Restore a nightly set (script):** replaces the current database and media. Put the original `.env` in place, pick
a set name, then:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/restore.ps1 heardloop-20261018T010000Z
```

```bash
bash scripts/restore.sh heardloop-20261018T010000Z
```

The script asks for `yes`, stops `api` and `worker`, restores, and starts them again. Hand-run form:
`docker compose run --rm -e CONFIRM_RESTORE=yes restore <set>`. If an **in-app** restore is interrupted and the
app stays in maintenance (503), run this script with a nightly set; it clears the maintenance flag when it
finishes.

**Copy nightly backups off the machine.** Point sync or an external disk at `BACKUP_DIR`. With a passphrase, the
copies are safer in cloud storage.

## 11. Updating

Owners may see a banner when a newer GitHub release is available (Settings → About has the same status and a
**Check now** button). Heardloop never installs an update from the browser: that would need the Docker socket
inside a web-facing container. On the host, after a backup, run `scripts/update.ps1` (Windows) or
`scripts/update.sh` (Linux/macOS). v0.10.0 adds a database migration that runs automatically, adds no audiences,
and switches reports to the 7-day window, so numbers can differ from v0.9.x (**Latest measurement** in the
selector shows the old view). Full steps: [INSTALL §11.2](INSTALL.md#update).

![Update available banner](assets/screenshots/update-banner.png)
