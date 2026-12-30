# Backlog Report Platform

A centralized web platform for SE, TPM, and DEV stakeholders to view, prioritize, and collaborate on Jira backlog reports — built on top of the existing **`jira-rel-review`** skill.

---

## Solution

A shared web application where:

- **Jira is the source of truth for status** (backlog status, NDP status, release status, hours).
- **The platform is the source of truth for collaboration** (rank/priority, comments, UAT ETA, PROD ETA, Developer assignment).
- Anyone with permission can click **"Update from Jira"** to refresh status fields while preserving user-edited fields.
- All stakeholders see the same live view — no more emailing Excel files.

```
┌─────────────┐     "Update"      ┌──────────────────┐     jira-rel-review     ┌──────┐
│  Web UI     │ ────────────────► │  Backend API     │ ──────────────────────► │ Jira │
│  drag/drop  │ ◄──────────────── │  + database      │ ◄────────────────────── │      │
│  comments   │   merged view     └──────────────────┘                         └──────┘
└─────────────┘
```

---

## Existing Skill (Foundation)

The platform wraps the existing Python skill at `jira-rel-review/`:

| Script | Purpose |
|--------|---------|
| `update_latest_reports.py` | Entry point — refreshes all three quarter reports |
| `export_regions.py` | Fetches Jira data, classifies NA/LAC, builds workbook |
| `export_hierarchy.py` | Jira API helpers, tree builder, field resolution |
| `regions.config.json` | Region JQL, domain filters, quarter config |

### Current report layout (Excel, to be replaced by web UI)

```
Report/
  AR_GL/AR_GL_Summary_<quarter>.xlsx   ← comprehensive (NA + LAC, AR + GL)
  AR/AR_Summary_<quarter>.xlsx          ← AR only
  GL/GL_Summary_<quarter>.xlsx          ← GL only
```

Each workbook contains:
- `summary` sheet with **Last Updated** timestamp
- Mapping sheets: `NA_AR`, `NA_GL`, `LAC_AR`, `LAC_GL`, etc.
- Tree sheets: `NA_GL_tree`, etc. (RELEASE → NDP → Backlog hierarchy)

### Mapping sheet columns (current)

The platform's own exports and working tabs use the standard layout described under
[The standard spreadsheet layout](#the-standard-spreadsheet-layout).

**Jira-sourced** (overwritten on every refresh): Status, NDP, NDP Status, NDP Deploy Date, Est h, Spent h, Assignee, etc.

**User-editable** (preserved on refresh): Developer, UAT ETA, PROD ETA, Comments, **Rank** (new in platform).

### Region classification rules (backend must enforce)

| Region | Rule |
|--------|------|
| **NA** | Key starts with `CISGL`, `CISAR`, `CIS`, `RPA-` or `TAX-` (CISGL/CISAR always NA, even if LAC-labelled) |
| **LAC** | Key starts with `MCAM`, `WMCC`, `WBRCC-`, or has label token `LAC` |
| **Any other project** (GROW, ...) | Jira's `Request Region`: `NA` or `LAC`; any other region (JP, Hyve, ...) stays out |
| **Exclude** | Key starts with `KSPE-` or `ITDRIVEN-`, or label contains `gl-killsp` |

**Which domain a backlog belongs to.** A backlog is a TDS-GL backlog when its `(SNX) Biz Domain`
is TDS-GL **or** its `Backlog Source` is `Biz -> TDS-GL` (a cascading select, matched with
`cascadeOption("Biz", "TDS-GL")`); the same for TDS-AR. So GROW-17 (Biz Domain and Backlog Source
both TDS-GL, Request Region LAC, Request Qtr 2027Q1) is in LAC_GL for 2027Q1.

Fetch from both NA and LAC JQL, merge, dedupe, then route each backlog to the correct region sheet. Never duplicate across NA/LAC.

**Which quarter a backlog belongs to.** In both regions, `"Request Qtr" ~ <quarter>` is the
backlog's quarter and `labels = <quarter>` also counts. Both match multi-quarter values, so a
backlog tagged `2026Q4,2027Q1` appears in both quarters' reports. This differs from the LAC
dashboard's own JQL, which uses labels alone.

**Routine releases are left out.** Backlogs whose release title starts with *Daily
Integrity Check* or *Kill* (e.g. "Kill DW_PROD work") are not part of any report: they are
dropped on sync and hidden on read, so the rule applies the moment it changes. It matches
the release, not the backlog's own summary, so enhancement work that merely mentions
"integrity" stays. The list is `EXCLUDED_RELEASE_TITLES` in `backend/app/config.py`. In a
circulated file, rows for excluded backlogs are flagged in *Update Status*, never deleted.

**NDP status colours**, the same on screen and in every workbook: Open blue (`DDEBF7`), QC
Approved orange (`F8CBAD`), IIC Approved pale yellow (`FFF2CC`), IT Leader Approved green
(`A9D08E`), IT Exec Approved amber (`FFE699`), Verified light green (`C6EFCE`). Each update
repaints every NDP Status cell on the working tabs, so an unchanged status gets its colour
and a status that moves to an uncoloured one loses the old colour; any other fill is
someone's own highlight and is left alone.

**Backlog status colours**, also the same on screen and in every workbook, by workflow
stage: 10 grey (`EBECF0`), 20 and 30 orange (`FFDFBA`), 40 to 60 blue (`DEEBFF`), 70 light
red (`FFD9D5`), 80 yellow (`FFF3A3`), 90 blue, 95 and 100 green (`E6FBC2`). 99-OnHold is
blue, as in the Jira workflow diagram. Status cells are repainted on each update like NDP
Status ones, whichever columns are ticked, and a file that only lacks its colours can still
be updated. The mapping lives in `frontend/src/backlogStatus.ts` and in `BACKLOG_FILLS` in
`backend/app/services/excel_export.py`; a test keeps the two the same.

### Jira credentials

```
JIRA_URL=https://jira.synnex.com
JIRA_PAT=<personal access token>
```

Stored in `.env` at workspace root. PAT must live on the server only — never exposed to the browser.

---

## Status: built and running

The platform runs locally today: FastAPI + SQLite behind a React + Vite UI, pulling live
Jira data through the `jira-rel-review` skill. Start with [Running it](#running-it), then
[Editing workflow](#editing-workflow-roles-and-snapshots).

---

## MVP Scope (Phase 1)

### Features

1. **Report views** — AR_GL, AR, GL for configured quarter (default `2026Q3`)
2. **Flat backlog table** — sortable, searchable grid per region/domain sheet, with a
   dropdown to view one backlog status at a time
3. **Tree view** — RELEASE → NDP → Backlog collapsible hierarchy
4. **"Update from Jira" button** — runs the skill server-side as a background job with a
   duration estimate; only ever refreshes Jira columns
5. **Drag-and-drop ranking** — per sheet, inside a snapshot
6. **Inline editing** — Developer, UAT ETA, PROD ETA, Comments
7. **Groups** — System Engineer, TPM, Developer; membership decides the Save button, and
   changing membership needs the admin passphrase
8. **One shared table** — every save updates the same table, with full save history by date and time
9. **Audit log** — who changed which field, from what to what, in which snapshot
10. **Excel export** — the visible view, styled like the skill's workbooks
11. **Spreadsheet analyzer** — upload a circulated Excel copy, diff it against the live
    report or the saved table, save the parts you keep into the table, and
    get your own workbook back with the same outcome written into it
12. **Spreadsheet updater** — refresh the team's working file where it lives in the GLreport
    SharePoint, or upload one, with the Jira columns brought forward, the dashboard's saved
    comments and ETAs written in, and the dashboard's column order applied
13. **NDP ageing** — the Tree view says how long each NDP has sat in its current status,
    green within a week, amber up to two, red and flagged beyond that

### Refresh rules

```
For each backlog key in the report:
  IF key exists in Jira response:
    overwrite  → Status, NDP, NDP Status, NDP Deploy Date, Est h, Spent h,
                  Assignee, Summary, Priority, Release, Release Title, etc.
  IF key is new in Jira (not in DB):
    insert
  IF key missing from Jira twice in a row:
    mark as archived / show stale badge

Snapshots are never read or written by a refresh, so user values cannot be lost.
```

### Out of scope for MVP (Phase 2)

- Custom columns per team
- Manual rows (backlogs not yet in Jira)
- Push notifications on NDP status change
- Multi-quarter comparison

---

## Tech Stack (as built)

| Layer | Technology | Rationale |
|-------|-----------|-----------|
| **Backend** | Python FastAPI | Reuses the existing `jira-rel-review` Python scripts directly |
| **Database** | SQLite via SQLAlchemy | Local file; Postgres is a connection-string change |
| **Frontend** | React + TanStack Table v9 + `@dnd-kit` | Spreadsheet-like grid with drag-and-drop |
| **Identity** | Name/email checked against group lists | No passwords; enough to attribute a save |
| **Hosting** | Your machine | Jira PAT stays server-side |

---

## Data Model (as built)

```
Report
  kind (AR_GL | AR | GL), quarter, last_jira_sync_at, last_sync_status, last_sync_error

BacklogSnapshot            -- Jira-owned, rewritten every sync, no user input
  report_kind, quarter, sheet, region, domain
  key                      -- e.g. CISGL-2412 (unique per report + sheet)
  release, release_title, ndp, ndp_status, ndp_deploy_date, summary, issue_type,
  status, assignee, reporter, priority, biz_domain, req_qtr, labels,
  backlog_source, est_h, spent_h
  archived, missing_streak, last_seen_at

User
  email (unique), name, role (SE | TPM | DEV | ADMIN)

ReportSnapshot             -- one save by one person
  report_kind, quarter, role, author_email, author_name, label,
  based_on_id, created_at

SnapshotRow                -- user values inside that save
  snapshot_id, sheet, key, rank, developer, uat_eta, prod_eta, comments

AuditLog
  actor, role, snapshot_id, quarter, report_kind, sheet,
  backlog_key, field, old_value, new_value, changed_at

SyncJob
  quarter, report_kind, state (running | done | failed), message,
  started_at, finished_at

NdpState                   -- when each NDP entered its current status
  ndp (key), status, status_since, source (jira | observed), checked_at
```

---

## API Endpoints

```
GET    /api/reports                            List reports for a quarter
GET    /api/quarters                           Quarters present in the database
POST   /api/quarters                           Open an empty quarter, e.g. 2026Q4
DELETE /api/quarters/:quarter                  Take an untouched quarter back off the list
GET    /api/reports/:kind/:quarter             The table (newest save); ?role=LIVE or ?snapshot_id=
GET    /api/reports/:kind/:quarter/tree        RELEASE -> NDP -> Backlog hierarchy
GET    /api/reports/:kind/:quarter/export      Download the view as .xlsx (?sheet=, ?status=)
POST   /api/reports/:kind/:quarter/refresh     Start a Jira sync (kind=ALL for all three)
GET    /api/sync/status?kind=GL                Job state, elapsed, and duration estimate

POST   /api/reports/:kind/:quarter/analyze              Upload an .xlsx, get a diff preview
                                                        (compare_with=LIVE|SE|TPM|DEV)
POST   /api/reports/:kind/:quarter/analyze/apply        Save the accepted changes as a snapshot
POST   /api/reports/:kind/:quarter/analyze/file-preview   What the upload itself would become
POST   /api/reports/:kind/:quarter/analyze/file-download  The upload, with the outcome in it
POST   /api/reports/:kind/:quarter/refresh-file         What a stale workbook would gain
POST   /api/reports/:kind/:quarter/refresh-file/download  The same workbook, brought up to date

GET    /api/sharepoint/:kind/:quarter          The quarter's SharePoint folder and its workbooks
POST   /api/sharepoint/:kind/:quarter/scan     One file: progress and every stale cell
POST   /api/sharepoint/:kind/:quarter/update   Rewrite it in place (needs the scan's token)

POST   /api/reports/:kind/:quarter/ndp-ages    Re-read NDP status dates from Jira (seconds)
GET    /api/ndp-age-rules                      The thresholds behind the colours

GET    /api/reports/:kind/:quarter/snapshots   Saves, optionally ?role=SE
POST   /api/reports/:kind/:quarter/snapshots   Save the current table as the author's role
GET    /api/snapshots/:id                      One snapshot's metadata
DELETE /api/snapshots/:id                      Remove a snapshot

GET    /api/users                              Group membership (open to everyone)
GET    /api/users/admin                        Is a passphrase set, and is this one right
POST   /api/users                              Add or move someone (needs X-Admin-Key)
DELETE /api/users/:id                          Remove from groups (needs X-Admin-Key)
POST   /api/users/identify                     Resolve a name or email to a role

GET    /api/audit?backlog_id=:id               Change history for one backlog
```

---

## Frontend Pages

| Page | Description |
|------|-------------|
| `/reports` | Report picker: AR_GL / AR / GL |
| `/reports/:kind/:quarter` | Main view: region tabs on top, then search, views, and update |
| `/reports/:kind/:quarter/tree` | Read-only RELEASE → NDP → Backlog tracker, filtered by NDP status |
| `/reports/:kind/:quarter/analyze` | Upload a spreadsheet, review the diff, save it into the table |
| `/reports/:kind/:quarter/update-file` | Upload a stale spreadsheet, download it up to date |
| `/admin/users` | Group membership for System Engineer / TPM / Developer |

### Main view layout

```
NA_AR | NA_GL | NA_AR+GL | LAC_AR | LAC_GL | LAC_AR+GL      <- region tabs
[ search ] [ Edit ] [ Import spreadsheet ] [ Update spreadsheet ]   [ Update from Jira ]
                     Last saved 09/02/2026 01:31 PM by ...           Last updated: ...
[ All statuses (95) v ] [ All NDPs v ] [ Deploy date ]   [ Export to Excel (all tabs) ] [ This tab only ]
```

The status dropdown narrows the table to one backlog status. Each entry carries its count
for the region sheet you are on, ordered by the number in the status name, so the row
count is part of the control rather than a separate label. The choice narrows the export
too, so a download matches what is on screen. Reordering is suspended while a single
status is selected, because ranking is decided across the whole sheet.

### Main table interactions

- Read-only until you click Edit and are matched to a group
- Drag the handle to reorder, or type a number straight into the Rank cell; repeated
  numbers are allowed, and ties fall back to release, NDP, then key order
- Changed cells are highlighted until saved
- Click a cell to edit Developer / UAT ETA / PROD ETA / Comments
- Click a backlog key for its change history
- Search box and status dropdown filter the current sheet; searching, sorting, or picking
  a single status suspends reordering
- Column headers work like the TD SYNNEX grids: click to sort, drag the ≡ header to move a
  column, drag its right edge to resize it (double-click the edge for the default width).
  Keyboard: Alt+arrows move the focused header, Alt+Shift+arrows resize it. No sign-in is
  needed. Moving a column opens a popup asking **Save order** or **Discard**; it stays up
  while you keep moving. Resizing is not a change: it applies at once, is remembered in
  your browser only, and is never saved for others or synced to exports or spreadsheets.
  See [Changing the order](#the-standard-spreadsheet-layout)
- **Export to Excel (all tabs)** is the default: every region sheet of the report in one
  workbook, one tab each, in saved order, with the user columns as last saved,
  NDP status cells colored with the skill's palette, and an `about` tab
  recording the source. Share this, and feed this to the Analyzer and the Updater, which
  can only cover the tabs a file actually contains
- **This tab only** narrows the same download to the region sheet on screen

### Tree page

The tree is a status tracker only, so nothing is editable there. It shows live Jira data
with the table's saved ranking. Above the tree sit status tabs — All statuses, Open, N/A,
IT Leader Approved, IIC Approved, QC Approved, Verified, and whatever else Jira returns —
so you can look at one status at a time or all of them together. Counts follow the region
sheet you are on.
- NDP status color-coded with the skill's palette (QC Approved red, IIC yellow, and so on)
- Under each NDP, and under *(no NDP)*, backlogs are grouped by their own status in workflow
  order (10, 20, 30, ...). Click a group to fold it
- Every NDP carries how long it has been in its status, and the row is tinted to match.
  See [How long NDPs sit in a status](#how-long-ndps-sit-in-a-status)

---

## Project Structure

```
backlog_manager/
  backend/
    app/
      main.py              FastAPI entry + CORS
      config.py            paths, report specs, default quarter
      db.py                SQLAlchemy engine/session
      models.py            Report, BacklogSnapshot, User, ReportSnapshot, SnapshotRow, AuditLog, SyncJob
      schemas.py           Pydantic response models
      routers/             reports.py, snapshots.py, users.py, audit.py, analyzer.py
      services/
        jira_sync.py       calls the skill, stabilizes search, flattens to rows
        merge.py           writes Jira rows only; never touches snapshots
        excel_export.py    builds the .xlsx download
        spreadsheet_layout.py    finds the header row, key column and fields in any copy
        spreadsheet_analyzer.py  file -> platform: diffs an upload against a view
        spreadsheet_updater.py   platform -> file: rewrites a stale file's Jira columns
        sharepoint.py            the GLreport folder via OneDrive: list, read, guarded write
        sheet_standard.py        puts working tabs into the standard layout, losing nothing
        ndp_age.py               when each NDP entered its status, and its colour
    .env                   ADMIN_KEY, never committed
    verify_parity.py       counts vs Excel + internal invariants
    test_snapshots.py      groups, identity, and snapshots surviving a refresh
    test_analyzer.py       analyzer parsing and diff rules, no server needed
    test_analyzer_api.py   export -> renamed copy -> preview -> partial apply
    test_updater.py        refresh keeps edits, ranks and highlighting, no server needed
    test_updater_api.py    export -> aged copy -> refreshed download
    test_quarters.py       opening, using and removing a quarter
    test_ndp_age.py        ageing thresholds and changelog reading, no server needed
    test_sharepoint.py     folder listing and the write guards, no server needed
    test_sharepoint_api.py SharePoint scan / update and NDP ages end to end, own server
    test_sheet_standard.py the standard layout: nothing lost, frozen tabs untouched
    backups/sharepoint/    the original of every SharePoint file the platform rewrote
    db_info.py             where the database is and what is in it
    requirements.txt
  scripts/
    setup.ps1              installs dependencies, builds the UI, creates backend/.env
    start.ps1              runs UI + API together on one port
  frontend/
    src/
      pages/               ReportsPage, ReportPage, TreePage, AnalyzerPage, UpdaterPage, UsersPage
      components/          BacklogTable, EditableCell, IdentityPrompt, UpdateButton, AuditDrawer
      api.ts, types.ts, useSync.ts, ndp.ts, styles.css
    package.json
  .cursor/skills/jira-rel-review/   the skill (Cursor loads it, backend imports it)
  README.md
  .env.example
```

---

## Editing workflow (one shared table)

There is one table per report and quarter. It shows live Jira data with the values people
last saved laid over it: rank, Developer, UAT ETA, PROD ETA, Package, IT Comment and TPM
Comment. (The old SE / TPM / DEV views are gone; every save, whoever makes it, updates the
same table.) Every save is kept as a **snapshot**, so the history is still there.

```mermaid
flowchart LR
  Table["The table (live Jira + last save)"] --> Edit["Click Edit"]
  Edit --> Who["Enter name or TD SYNNEX email"]
  Who --> Change["Drag to rank, fill Developer / ETAs / Comments"]
  Change --> Save["Save"]
  Save --> Table
  Save --> File["Next Update spreadsheet writes it into the file"]
```

1. **Groups first.** Open **Users** in the top nav and add each person's TD SYNNEX email
   to System Engineer, TPM, or Developer. Nobody can edit until they are in a group.
   Everyone can read the group list, but adding and removing members requires clicking
   **Unlock admin** and entering the passphrase from `backend/.env` (see below). The
   passphrase is held in memory only, so closing the tab locks it again.
2. **Edit.** The Edit button sits under the search bar. It asks
   `Please enter your name or TD SYNNEX email address:`, matches the entry against the
   groups, and shows `Editing as <name>` before unlocking the table. An unrecognized
   entry is refused with a message pointing at the Users page.
3. **Change.** While editing, the drag handle reorders rows and the user cells accept
   input. Changed cells are highlighted and counted; nothing is written to the server yet.
4. **Save.** Saving writes one snapshot (recorded under the editor's group) and one audit
   row per changed field. The next save, by anyone, builds on it. "Last saved ... by ..."
   next to Update from Jira says whose save the table shows.

Jira columns always show current data; only the user columns and the row order come from
the save. That means a save cannot go stale on status.

Ranking is per sheet, so `NA_GL` is ordered independently from `LAC_GL`. Where nothing has
been ranked yet, rows are numbered by their position in Jira order rather than shown as
zero. Those position numbers are never written into a spreadsheet; only saved ranks are.

The API still answers `?role=LIVE` (bare Jira data) and `?snapshot_id=` (one earlier save).

## Opening a new quarter

Backlogs roll over every quarter, so the quarter list is not fixed. The dropdown on the
Reports page ends with **+ Add quarter...**, which opens a box already filled in with the
quarter after the one on screen — `2026Q3` suggests `2026Q4`, `2026Q4` suggests `2027Q1`.

The new quarter appears immediately with the same three reports, **all empty**, and stays
that way until someone presses **Update from Jira**. That sync puts the quarter name
straight into the skill's JQL, so `2026Q4` fetches `"Request Qtr" ~ 2026Q4` for NA and
`labels = 2026Q4` for LAC, and the rows it stores are that quarter's.

The name is validated as four digits, `Q`, then `1`-`4`, because it is substituted into the
query verbatim and a typo would otherwise sync an empty report with no explanation.
Lower case and stray spaces are accepted and normalized. A quarter that is still empty can
be taken back off the list with the **Remove** button next to the dropdown, which is the way
out of a mistyped name; once it holds backlogs or saves, that button refuses.

## Importing a spreadsheet someone sent back

Copies of the report still circulate by email, and they come back with other people's
ranking, comments, developer names, and ETAs in them. **Analyzer** in the top nav (or
**Import spreadsheet** next to Edit) takes one of those files, works out what it is
saying, and shows the difference before anything is written.

```mermaid
flowchart LR
  Drop["Drop an .xlsx"] --> Read["Match columns and keys"]
  Read --> Diff["Compare with the chosen baseline"]
  Diff --> Review["Diff: - current, + from the file"]
  Review --> Pick["Untick what you do not want"]
  Pick --> Save["Save into the table"]
```

1. **Identify.** Same check as editing: only System Engineer, TPM, and Developer members
   can import, and the endpoints refuse anyone else rather than relying on the UI.
2. **Choose what to compare against.**

   | Baseline | What the diff means |
   |----------|---------------------|
   | **The table as last saved** (default) | What the report page shows. Use this to see only what the copy adds on top of what is already agreed |
   | **Latest backlog report** | The live Jira pull with nothing saved over it. Everything the file fills in reads as incoming — use this to see the whole of what a copy is carrying |

   Either way the result is saved into the one table, built on its newest save, so rows
   the file says nothing about keep what they had.
3. **Drop the file.** `.xlsx` or `.xlsm`, up to 25 MB. An `.xls` is refused with a note to
   re-save it.
4. **Read the diff.** A commit-style view, one card per backlog: the key, its sheet,
   status and summary, then each field as a red `−` line for what the baseline holds and
   a green `+` line for what the file says, tagged `added` or `changed`. Tick boxes sit on
   every line and on the card, so a whole backlog or a single cell can be dropped.
   Alongside it: a stat bar (`+n added  ~n changed  n identical  n not in the report`),
   column filters with counts, and an **Already identical** tab listing the rows the file
   speaks about that the baseline already agrees with — so an empty diff is visibly a
   result rather than a failure.
5. **Preview your own file.** **Preview updated spreadsheet** shows what the workbook you
   uploaded would become, cell by cell and grouped by tab, without writing anything. Its
   Rank, Developer, UAT ETA, PROD ETA and Comments are set to what the table will
   hold once the import lands — the changes you kept, plus anything the table already had
   which your copy was missing; a change you dropped reverts to the table's value. Jira
   columns and every other cell are left alone, and no rows are added or removed.
6. **Apply and export.** One button does both halves: the accepted lines are written as a
   new save of the table — authored by whoever uploaded, labelled with the file
   name, one audit row per applied cell — and the same outcome is written into your
   workbook, which downloads immediately. Your copy and the shared view cannot drift
   apart, because both come from the same merged rows.

The analyzer only ever imports the columns people type into. If the upload's Jira columns
have gone stale as well, the summary says how many cells and links to the Updater below,
which is the tool for writing Jira data back into a file.

### What the analyzer works out for itself

| Situation | Behavior |
|-----------|----------|
| Columns renamed (`Dev Owner`, `Remarks`, `Go-Live`, `#`) | Matched by alias, ignoring case, spaces and punctuation |
| Title rows or notes pasted above the table | The header row is the one that matches the most known columns, searched over the first 15 rows |
| No column named for the key | A column whose values look like `CISGL-2412` is used instead |
| Several region tabs in one workbook | Every tab is read and reported separately: `NA_GL: 108/108 rows → NA_GL`. A file holding one tab is compared on that tab only, and the preview says so |
| `about`, `summary`, and `_tree` worksheets | Skipped, and listed as skipped, so tree sheets cannot double-count |
| Backlogs that are not in this report | Reported as unmatched and left out, never inserted |
| Empty cells | Ignored. An upload can add or change a value but never clears one |
| Only the spacing or casing differs | Counted as identical, not offered as a change |
| Real dates, or numbers stored as floats | Normalized to `YYYY-MM-DD` and whole numbers before comparing |
| Worksheet named after a region sheet | Its rows are pinned to that sheet, ranking included |
| A key that lives in `NA_AR` **and** `NA_AR+GL` | Text goes to both; ranking is held back with a warning, because rank only means something inside one sheet |

Jira-owned columns in the file — status, NDP, hours, assignee — are read past and never
compared. Jira stays the source of truth for those, so an old copy cannot roll them back.

## Bringing an old spreadsheet up to date

The analyzer above pulls a file's edits **into** the platform. This does the opposite,
for the case where the file is what everyone is working in and it is the file that has
gone stale.

> A report was exported and shared a week ago. Since then the TPM and the stakeholders
> have ranked it, commented on it and highlighted rows — but Jira has moved on too.
> Statuses advanced, an NDP was approved, `CISGL-2556` was raised and did not exist when
> the file was made, and one backlog was dropped. The spreadsheet everyone is working in
> is now wrong about Jira and right about everything else.

**Updater** in the top nav (or **Update spreadsheet** next to Edit) takes that file and
gives it back with the Jira columns rewritten and the dashboard's saved values written in.

```mermaid
flowchart LR
  Drop["Drop the old export"] --> Match["Match sheets, rows and columns"]
  Match --> Diff["Compare Jira columns with the platform"]
  Diff --> Review["Preview: in your file vs now in Jira"]
  Review --> Pick["Choose columns, additions, flags"]
  Pick --> Down["Download the same workbook, updated"]
```

| What it does | Detail |
|--------------|--------|
| **Refreshes Jira columns** | Status, NDP, NDP Status, NDP Deploy Date, Release, Summary, Assignee, Est h, Spent h and the rest. Tick only the columns you want; every one is listed with the number of cells behind it |
| **Adds what was raised since** | Backlogs the platform has and the file does not are appended at the bottom of their sheet, styled like the rows above them, with the user columns left empty |
| **Flags what Jira dropped** | Rows the report no longer returns, or that went archived, are kept exactly as they are and marked in an `Update Status` column — nothing is ever deleted, because people's comments live on those rows |
| **Writes the dashboard's values** | Rank, Developer, UAT ETA, PROD ETA, Package, IT Comment and TPM Comment as last saved on the dashboard go into the file (they are listed with the Jira columns and can be unticked). A dashboard cell left **blank never clears** text typed in the file, and only ranks someone saved are written, never position numbers |
| **Leaves your work alone** | Fills, fonts, formulas, merged cells and conditional formatting survive the round trip, as does any text the dashboard has nothing for |
| **Sections the preview by tab** | Changes are grouped under the worksheet they came from — `NA_GL`, `LAC_GL`, and for AR_GL all six — never interleaved into one flat list. Each section counts its cells and its status moves |
| **Tags what kind of change it is** | Backlogs the file has never seen are tagged **New** in green, on a green panel. Movement in Status or NDP Status is tagged **Status Update** in the same amber as *IT Exec Approved*. Rows Jira stopped returning are tagged **Removed** |
| **Records what it did** | An `update log` sheet lists every cell it changed, was → now, plus the counts and the Jira timestamp behind them |
| **Colors Status and NDP Status** | Every cell in both columns carries its status's colour, so an approval or a backlog moving on is visible at a glance |
| **Re-stamps the timestamp** | An `about` or `summary` sheet claiming an old "Jira last updated" is corrected |

The comparison ignores cosmetic differences — whitespace, casing, `8` against `8.0`, a
real date against a typed one — so the preview only lists cells that genuinely disagree.
Running the updater on a file it has already refreshed finds nothing left to do.

**Two things to know.** The Jira data used is whatever the last sync pulled, so press
**Update from Jira** on the table first if that timestamp looks old; the preview shows it.
And openpyxl rewrites the workbook, which preserves everything above but drops embedded
charts and images — keep those in a separate file.

### Backlogs the report's query no longer returns

A report leaves out 100-Done backlogs with no hours logged, and any project the region rules
do not list. So a backlog that finishes can drop out of the report at exactly the moment its
new status matters. Before
refreshing a file, the Updater asks Jira directly, by key, for every row in it the report
does not currently return, using the same fields, record builder and release / NDP lookup as
a sync, and refreshes those rows like any other. Excluded projects and releases are not
fetched; their rows are only flagged. They are listed as **Refreshed straight from
Jira** in the preview and noted in *Update Status*, and they count in the progress panel's
"In Jira now" column.

Archived data is never used to rewrite a file. It is whatever the last sync that saw the
backlog recorded, and can be older than the file: refreshing from it once turned a
`100-Done` back into `20-RequirementCompleted`. A row Jira cannot be asked about is flagged
and left exactly as it was.

## The standard spreadsheet layout

Every working tab follows one layout: **UAT ETA** and **PROD ETA** right after NDP Status,
**Project Info** then **Priority** just left of Backlog Key, **Developer** just right of it,
**Labels**, **Req Qtr** and **Approved Qtr** right after Summary,
**Package** after Assignee, and the old Comments split into **IT Comment** and **TPM Comment**.
Issue Type and Reporter are not part of it; standardising a working tab removes them.

```
Rank | Release | Release Title | NDP | NDP Status | UAT ETA | PROD ETA | NDP Deploy Date |
Project Info | Priority | Backlog Key | Developer | Summary | Labels | Req Qtr | Approved Qtr |
Status | Assignee | Package | Biz Domain | Backlog Source | Est h | Spent h |
IT Comment | TPM Comment
```

**Changing the order.** On a report page, drag a column header to move it; no sign-in is
needed. A popup asks **Save order** or **Discard**. A saved order (`column_order` in the
`app_settings` table) is for everyone: the grid, every Excel export and the next **Update
spreadsheet** follow it, moving each column's values, fills and widths with it. Column
widths you drag on the dashboard stay in your browser (`localStorage`) and never reach a
file. **Reset columns** goes back to the order above and clears your browser's widths.

**SharePoint location.** The Users page shows the SharePoint link (`{quarter}` is filled
in) and the synced GL_BL folder the platform reads and writes. It only affects the
platform running on that PC, so anyone can **Change** it, with no passphrase; both are
saved exactly as typed, and the page says if the folder is not on the PC yet. Empty
fields fall back to `SHAREPOINT_WEB_URL` / `SHAREPOINT_DIR` in `.env`, or to searching
the usual OneDrive locations.

**Starting from the template.** A fresh clone, or a quarter nobody has a file for yet, has
no spreadsheet to update. The Spreadsheet updater offers **Template**: the report's
workbook with headers and every region's Priority_List tab but no backlogs, already named
`<kind>_<quarter>_updated_<today>.xlsx`. Save it into `GL_BL\<quarter>\Updated` (or drop
it on **Upload a file**), scan it and press **Update**: every live backlog is added. Run
**Update from Jira** on the report first if the platform has no backlogs yet.

**Labels** holds only quarter tags (`2027Q1`, `2026Q4, 2027Q1`); every other Jira label (e.g.
`BR_TAX_REFORM`) goes to **Project Info**. A backlog with no quarter label has Labels empty.

A row the Updater adds to a file is written with every Jira column, whichever columns were
ticked for refreshing the rows already there.

A sync looks up, by key, every row Jira stopped returning. If Jira now files it under another
domain (TAX-221 moved from TDS-GL to TDS-Credit), it is archived on that sync instead of after
two missed syncs.

The table has thin borders around and between every cell (Excel's Outline + Inside), from the
header to the last filled row, in exports and in every tab the Updater writes.

It is defined once, as `COLUMNS` in `services/excel_export.py`, and everything follows it:
the table on screen, every Excel export (GL, AR and AR + GL alike), and every tab the
Updater writes.

**Priority lists are the working tabs.** Exports name each tab as its region's priority
list for the quarter, e.g. `Q4_NA_GL_Priority_List`, and those names are read back as their
region sheet. Once a workbook has any `_Priority_List` tab, only those tabs are updated by
the Updater or read by the Analyzer; plain `NA_GL` / `LAC_GL` tabs beside them are kept as a
frozen record and never touched. A workbook with no priority-list tabs, such as an older
upload, is worked on whole, as before.

**Bringing an existing tab into line.** Before the Updater writes a working tab that is not
yet in the standard layout, it rearranges it, and the preview lists what will change per tab
before anything is written:

- each recognised column moves to its standard place under its standard title, so a
  legacy `Comments` column becomes `IT Comment` with all its text, and `package` becomes
  `Package`;
- a column the tab lacks is added empty, styled like the row's neighbouring cell so a
  highlighted row stays highlighted all the way across;
- an unrecognised column is kept, after the standard ones, never dropped;
- `Update Status` stays last.

Values, fills, fonts, number formats and widths move with their column. Run on the team's
real 2026Q4 file, every one of its 5,690 filled cells came out under the same tab and column
heading; a tab already in the layout is left byte-for-byte as it was.

**In the platform**, the original Comments field is the IT Comment: everything written before
the split shows there. TPM Comment and Package are new editable columns beside it, saved in
snapshots, exported, and imported by the Analyzer (headers such as `IT Comment`, `TPM Comment`,
`Comments`, `package` are all recognised).

## Keeping the SharePoint copy current

The team works in a spreadsheet kept in the GLreport SharePoint, under
`GL_BL/<quarter>/Updated`. Instead of downloading it, uploading it to the Updater and
uploading the result back, the Updater page reads that folder directly and writes the
refreshed file back where it was.

**How it reaches SharePoint.** Through OneDrive sync, not the Graph API. Graph would need an
Azure AD app registration and admin consent from IT; OneDrive sync needs neither, works
under the tenant's existing security policies, and carries every write back to SharePoint
with version history. The platform reads and writes local files only, all of it in
`services/sharepoint.py`, so a Graph backend could replace that one module later.

**One-time setup, per PC that runs the platform:**

1. Open the folder in SharePoint and go up to **GL_BL**.
2. Select **GL_BL** and choose **Add shortcut to My files**. Doing it on GL_BL rather than on
   one quarter's folder covers every quarter, including ones opened later.
3. Wait for it to appear in File Explorer. Current OneDrive puts it at
   `OneDrive - TDSYNNEX\Shortcuts\GL report - GL_BL`; older builds at `OneDrive - TDSYNNEX\GL_BL`.
   Either is found automatically.

The platform finds it there on its own. If the library is synced somewhere else, set
`SHAREPOINT_DIR` in `backend/.env` to the local folder that stands for GL_BL. Until the
folder exists, the Updater shows these same steps and a **Check again** button.

**Using it.** Open **Updater** on the report. The SharePoint folder is the default source:
it lists the quarter's workbooks, newest first, and scans the newest one for this report
straight away. A scan shows

- **Progress since this file was made** — for each backlog status and each NDP status, how
  many the file has against how many Jira has now, with the change. The counts reconcile:
  what Jira has now is the file, less what Jira dropped, plus what was raised since.
- every stale cell, sectioned by tab and tagged **Status Update** or **New**, exactly as for
  an uploaded file.

**Update on SharePoint** then writes those changes into the file in place, so every link to
it in Teams or email keeps working. It asks who you are first, because it changes a file the
whole team shares.

| Guard | What it prevents |
|-------|------------------|
| The file must be unchanged since the scan | A colleague saving between your preview and your update. The update is refused and you scan again, so what lands is exactly what you approved |
| The file must not be open in Excel on this PC | Excel's AutoSave writing its open copy back over the update minutes later, so the changes silently vanish. Checked three ways: Excel's `~$` owner file, an Excel or Excel-for-the-web window titled with the workbook (a file opened from OneDrive leaves no `~$` file), and the file refusing an exclusive open. **Update on SharePoint** stays disabled while any of them is true |
| The original is copied to `backend/backups/sharepoint/` first | Needing a browser to get the old version back. SharePoint's version history has it too |
| New bytes are written beside the file and renamed over it | OneDrive ever uploading half a workbook |
| File names are resolved inside the quarter's folder only | A crafted name reaching any other file |

Someone with the file open on *another* PC leaves no trace on this one. If they save
before the update, the first guard catches it. If their AutoSave lands after it, the page
catches that instead: about a minute and a half after an update it scans the file again,
and if the changes have been undone it says so in red and puts the file back on screen to
update again once everyone has closed it.

**Refresh** re-reads the folder *and* re-scans the file on screen, so after closing Excel or
after someone else saves, one click shows the file as SharePoint has it now.

The comparison is against the platform's last Jira pull. If that is more than a day old the
page says so: press **Update from Jira** on the table first, or the file is brought up to
that older point rather than to today. Uploading still works for anything that does not
live in this folder: the **Upload a file** tab is the old flow, unchanged.

## How long NDPs sit in a status

The Tree view puts a time on every NDP: how long it has been in the status it is in now.

| Colour | Time in the current status | |
|--------|----------------------------|-|
| Green | within a week | on track |
| Amber | over a week, up to two | at risk |
| **Red** | over two weeks | **flagged**: the row is tinted red with a bar down its edge, and its release says how many it holds |

A summary bar above the tree counts each colour for the tab you are on; click one to show
only those NDPs.

**Where the dates come from.** The NDP's own Jira changelog: the last time its status was
set to what it is now. So an NDP stuck for three weeks shows three weeks the first time
this runs, not zero; an NDP sent back and re-approved starts counting again from the
re-approval; one never moved counts from its creation. All of a report's NDPs are read in
one or two searches, a few seconds, both as part of **Update from Jira** and from the
**Refresh NDP ages** button on the Tree page.

**What is never flagged.**

- *Finished*: Verified, Deployed, Closed, Done, Cancelled, Rejected. How long ago an NDP
  finished is not a problem.
- *Not yet submitted*: Open. An NDP normally waits in Open while its backlogs are built, so
  its age is shown in grey but it never goes amber or red.

**When a date is not used.** If Jira has moved an NDP on since the report was last synced,
the report's status is out of date and so is any age measured against it. The NDP then
shows *Jira now: Verified* (or wherever it went) instead of an age, and the page suggests
**Update from Jira**. If Jira cannot be reached, ages fall back to the first sync that saw
the status, shown with a **+** as "at least this long".

The thresholds and both status lists live in `backend/app/config.py`; the day counts can
also be set with `NDP_AGE_WARN_DAYS` and `NDP_AGE_FLAG_DAYS` in `backend/.env`. The legend
reads them from the API, so it cannot disagree with the colours.

## Resolved questions

| # | Question | Decision |
|---|----------|----------|
| 1 | Hosting | Runs as one process on a laptop today; the same build can be hosted internally later. |
| 2 | Auth | No login. Editors type a name or email checked against the group lists; group management is gated by one shared passphrase. |
| 3 | Who can click "Update" | Anyone. It only refreshes Jira data and cannot touch snapshots. |
| 4 | Ranking scope | Per sheet, inside a snapshot. |
| 5 | MVP users | Small team; add each member on the Users page. |
| 6 | Quarter handling | Switchable, and new quarters are opened from the UI. Quarter is part of every route and API call; default `2026Q3`. |

---

## Running it

Prerequisites: **Python 3.11+** and **Node 20+**, plus a Jira personal access token.
On Windows, `py` and `npm` must work from PowerShell.

```powershell
git clone <this repo>
cd backlog_manager

# Installs Python packages, builds the UI, and creates backend\.env
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1

# Paste your Jira token into backend\.env  ->  JIRA_PAT=...

powershell -ExecutionPolicy Bypass -File scripts\start.ps1
```

`start.ps1` serves the UI and the API together on <http://127.0.0.1:8000/> and opens your
browser. Use `-Port 9000` for a different port, or `-Share` to let others on your network
reach it. Stop with Ctrl+C.

First run: the report tables are empty until you press **Update from Jira**. To edit
anything, add yourself on the **Users** page first, which needs the `ADMIN_KEY` that
`setup.ps1` generated into `backend\.env`.

Every install keeps its own database, so snapshots are not shared between machines until
the app is hosted somewhere central.

### Working on the code

Run the two processes separately to get hot reload. Vite proxies `/api` to the backend,
and the backend skips serving the built UI whenever it is started this way.

```powershell
cd backend; py -m uvicorn app.main:app --reload    # API on 8000
cd frontend; npm run dev                           # UI on 5173
```

**Update from Jira** runs as a background job. The button shows `Updating...` and, in the
same spot as the timestamp, an estimate such as `About 1m 20s left (est. 2m 15s)` derived
from how long recent syncs of the same scope actually took. Nothing else blocks while it
runs, and data is never re-pulled just because you opened or switched a report. Only the
button starts a sync.

### Where the data lives

Everything is in one SQLite file, `backend/backlog.db` by default: Jira rows, snapshots,
groups, the audit trail, and sync history. Any SQLite client opens it — in DBeaver, create
a SQLite connection and point Path at that file. Read it freely while the app runs, but
stop the app before writing to it.

Keep that file out of OneDrive, Dropbox, or any synced folder. Sync tools copy the file
while SQLite is writing to it, which causes locking errors and can corrupt the database.
If the repo itself lives in a synced folder, set an unsynced path instead:

```
# backend/.env
DATABASE_URL=sqlite:///C:/backlog_manager/backlog.db
```

`py db_info.py` from `backend` prints the current file, its size, and the row count of
every table.

### Verification scripts

```powershell
cd backend
py verify_parity.py 2026Q3    # per-sheet counts vs the skill's Excel + internal invariants
py test_snapshots.py          # groups, identity check, and snapshots surviving a Jira refresh
py test_analyzer.py           # analyzer parsing and diff rules; needs no server
py test_analyzer_api.py       # export -> renamed copy -> preview -> partial apply
py test_updater.py            # refresh keeps edits, ranks and highlighting; needs no server
py test_updater_api.py        # export -> aged copy -> refreshed download
py test_quarters.py           # opening, using and removing a quarter
py test_ndp_age.py            # ageing thresholds and changelog reading; needs no server
py test_sharepoint.py         # folder listing and the write guards; needs no server
py test_sharepoint_api.py     # SharePoint scan / update and NDP ages, end to end
py test_sheet_standard.py     # standard layout: nothing lost, frozen tabs untouched
```

`test_analyzer_api.py`, `test_updater_api.py`, `test_quarters.py` and `test_snapshots.py`
call a running app on port 8000 and clean up after themselves. Set
`BACKLOG_API=http://127.0.0.1:9000` to point them at a different port.

`test_sharepoint_api.py` needs no running app: it starts its own on a free port, against a
copy of the database and a temp folder standing in for SharePoint, so it never touches
real data or the team's real files. It does read the NDP changelogs from Jira.

`verify_parity.py` also asserts invariants the Excel files cannot: `NA_AR+GL` must equal
`NA_AR` united with `NA_GL`, and each sheet must be identical across the reports
containing it.

---

## How the sync works

`backend/app/services/jira_sync.py` imports the skill's `build_report_workbook()`, which
returns the classified data in memory before any Excel is written, so the region,
exclusion, and dedupe rules are inherited rather than reimplemented. Two behaviors are
wrapped on top of it for the platform:

- **Stabilized search.** Jira intermittently drops trailing results under load. Two
  consecutive runs a minute apart returned 87 and 86 rows for the same query. Each search
  is repeated until two passes agree and results are unioned, so a short pass can only
  add rows, never remove them. Without this, a transient under-fetch would flag live
  backlogs as archived.
- **Response decoding.** Some Jira summaries contain Windows-1252 bytes (en-dash `0x96`)
  that are invalid UTF-8. The response charset is honored with a cp1252 fallback instead
  of substituting replacement characters.

Persistence keeps Jira data and user data in separate tables (`backlog_snapshots` vs
`report_snapshots` / `snapshot_rows`), so a sync physically cannot overwrite user input.
A key that Jira omits is only marked `archived`, and only after two consecutive syncs
omit it, because a single short response would otherwise flag live backlogs as stale.

---

## Success Criteria

- [x] All three reports (AR_GL, AR, GL) viewable in browser without Excel
- [x] "Update from Jira" refreshes status within one click
- [x] User fields (rank, developer, UAT ETA, PROD ETA, comments) survive a Jira refresh
- [x] Drag-and-drop ranking works per sheet
- [x] Tree view shows RELEASE → NDP → Backlog hierarchy
- [x] Region rules enforced (CISGL → NA, MCAM → LAC, KSPE excluded)
- [x] Editing requires group membership; the Save button names the editor's role
- [x] SE / TPM / DEV views with a full snapshot history by date and time
- [x] Audit log captures all user edits with role and snapshot
- [x] A circulated Excel copy can be uploaded, previewed against a view, and merged in part
- [x] A stale exported report can be refreshed in place, keeping ranks, comments and highlighting
- [x] The team's file in SharePoint is scanned against Jira and updated where it lives
- [x] NDPs show how long they have been in their status, flagged after two weeks

## Statistics tab: quarterly capacity

Next to the region tabs (NA_GL, LAC_GL, ...) on a report page, **Statistics** compares what the
team can commit in the quarter with what is booked.

```
capacity = developers x hours/day x days/week x weeks/month x months x efficiency
default  = 7 x 8 x 5 x 4 x 3 = 3360 h x 80% = 2688 h
```

The 80% allows for holidays and sick days. **Booked** is the sum of the Est h of the quarter's
live backlogs, per region. The pie shows NA booked, LAC booked and what is still to commit; when
bookings exceed capacity it splits the booked hours instead and the "Over capacity" tile shows by
how much. Backlogs without an Est h count as 0 h and are counted in the table.

A backlog requested for several quarters (`2026Q4,2027Q1`) counts its full Est h in each of them.

**Editing.** *Edit calculation* asks who you are (SE, TPM or DEV, as for any edit) and saves the
inputs for that report and quarter (`capacity_plans` table; `GET/PUT/DELETE
/api/reports/{kind}/{quarter}/capacity`). A quarter with no plan of its own uses the latest
earlier quarter's plan, else the default. *Reset* removes the quarter's own plan.
