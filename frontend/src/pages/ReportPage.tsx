import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'

import {
  exportUrl,
  getReport,
  getSettings,
  resetColumnOrder,
  saveColumnOrder,
  saveSnapshot,
  setBacklogFlags,
} from '../api'
import AuditDrawer from '../components/AuditDrawer'
import BacklogTable from '../components/BacklogTable'
import CapacityPanel from '../components/CapacityPanel'
import IdentityPrompt from '../components/IdentityPrompt'
import UpdateButton from '../components/UpdateButton'
import { NDP_LEGEND, formatSyncTime } from '../ndp'
import {
  type BacklogFlagsPatch,
  type BacklogRow,
  type EditableField,
  type ReportDetail,
  type SettingsView,
  type UserInfo,
} from '../types'
import { useSync } from '../useSync'

const ALL_STATUS = 'ALL'
// Not a region sheet: the tab after them that shows the quarter's capacity plan.
const STATS_TAB = '__statistics__'
const NO_STATUS = 'N/A'
const ALL_NDP = 'ALL'
const NO_NDP = '(no NDP)'

/** NDP Deploy Date as stored (MM/DD/YYYY) -> YYYY-MM-DD, comparable with a date input. */
function isoDeployDate(value: string): string | null {
  const m = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec((value ?? '').trim())
  return m ? `${m[3]}-${m[1].padStart(2, '0')}-${m[2].padStart(2, '0')}` : null
}

// Statuses read like "20-RequirementCompleted", so order by the leading number
// rather than alphabetically, which would put 100-Done before 10-Placeholder.
function statusRank(status: string): [number, string] {
  const lead = Number.parseInt(status, 10)
  return [Number.isNaN(lead) ? Number.MAX_SAFE_INTEGER : lead, status]
}

// Column widths are a view setting of this browser only: resizing is not a change to
// the report, is never saved for others, and never reaches an export or a spreadsheet.
const WIDTHS_KEY = 'backlog.columnWidths'

function storedWidths(): Record<string, number> {
  try {
    const value = JSON.parse(localStorage.getItem(WIDTHS_KEY) ?? '{}')
    return value && typeof value === 'object' && !Array.isArray(value) ? value : {}
  } catch {
    return {}
  }
}

export default function ReportPage() {
  const { kind = '', quarter = '' } = useParams()

  const [detail, setDetail] = useState<ReportDetail | null>(null)
  const [rows, setRows] = useState<BacklogRow[]>([])
  const [sheet, setSheet] = useState('')
  const [status, setStatus] = useState(ALL_STATUS)
  const [ndpFilter, setNdpFilter] = useState(ALL_NDP)
  const [deployFrom, setDeployFrom] = useState('')
  const [deployTo, setDeployTo] = useState('')
  const [globalFilter, setGlobalFilter] = useState('')
  const [error, setError] = useState<string | null>(null)

  const [editor, setEditor] = useState<UserInfo | null>(null)
  const [promptOpen, setPromptOpen] = useState(false)
  // The column order everyone shares, and a move waiting on Save / Discard.
  const [savedOrder, setSavedOrder] = useState<string[] | null>(null)
  const [orderSaved, setOrderSaved] = useState(false)
  const [orderDraft, setOrderDraft] = useState<string[] | null>(null)
  const [orderBusy, setOrderBusy] = useState(false)
  const [widths, setWidths] = useState<Record<string, number>>(storedWidths)
  const [dirty, setDirty] = useState<Set<string>>(new Set())
  const [saving, setSaving] = useState(false)
  const [saveNote, setSaveNote] = useState<string | null>(null)
  const [auditRow, setAuditRow] = useState<BacklogRow | null>(null)
  const [showRemoved, setShowRemoved] = useState(false)
  const [flagBusy, setFlagBusy] = useState<string | null>(null)

  const editing = editor !== null

  // The one shared table: live Jira data with the newest save laid over it.
  const load = useCallback(
    async () => {
      try {
        const d = await getReport(kind, quarter)
        setDetail(d)
        setRows(d.items)
        setDirty(new Set())
        setSheet((current) =>
          current === STATS_TAB || (current && d.sheets.includes(current))
            ? current
            : (d.sheets[0] ?? ''),
        )
      } catch (e) {
        setError((e as Error).message)
      }
    },
    [kind, quarter],
  )

  const sync = useSync(kind, () => load())

  useEffect(() => {
    load()
  }, [load])

  const applySettings = (s: SettingsView) => {
    setSavedOrder(s.columns.map((c) => c.field))
    setOrderSaved(s.columns_saved)
  }

  useEffect(() => {
    getSettings()
      .then(applySettings)
      .catch(() => undefined) // the standard layout still works
  }, [])

  // Moving a column only changes this screen until Save in the popup.
  const moveColumns = (order: string[]) =>
    setOrderDraft(order.join(',') === (savedOrder ?? []).join(',') ? null : order)

  // Resizing applies at once and stays in this browser; nothing to save or sync.
  const resizeColumns = (next: Record<string, number>) => {
    setWidths(next)
    try {
      localStorage.setItem(WIDTHS_KEY, JSON.stringify(next))
    } catch {
      // storage full or blocked: the widths still apply until the page is reloaded
    }
  }

  const saveOrder = async () => {
    if (!orderDraft) return
    setOrderBusy(true)
    setError(null)
    try {
      applySettings(await saveColumnOrder(orderDraft))
      setOrderDraft(null)
      setSaveNote(
        'Column order saved for everyone. Excel exports and the next Update spreadsheet use it.',
      )
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setOrderBusy(false)
    }
  }

  const resetColumns = async () => {
    if (!orderSaved) {
      resizeColumns({}) // only this browser's widths to undo
      return
    }
    if (!window.confirm('Put every column back in its standard place, for everyone? Widths you set in this browser go back to their defaults too.')) return
    setOrderBusy(true)
    setError(null)
    try {
      applySettings(await resetColumnOrder())
      resizeColumns({})
      setOrderDraft(null)
      setSaveNote('Columns are back in the standard order.')
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setOrderBusy(false)
    }
  }

  const removedCount = useMemo(
    () => rows.filter((r) => r.sheet === sheet && r.removed).length,
    [rows, sheet],
  )
  const sheetRows = useMemo(
    () => rows.filter((r) => r.sheet === sheet && (showRemoved || !r.removed)),
    [rows, sheet, showRemoved],
  )

  // Applied at once (not part of Save): removing a backlog or its stale tag is a
  // call on the report itself, not on a saved table. Rows are patched in place
  // so edits not saved yet survive.
  const handleFlags = async (row: BacklogRow, patch: BacklogFlagsPatch) => {
    if (!editor) return
    setFlagBusy(row.key)
    setError(null)
    try {
      const flags = await setBacklogFlags(kind, quarter, row.key, editor.email, patch)
      setRows((prev) =>
        prev.map((r) =>
          r.key === row.key
            ? {
                ...r,
                archived: flags.archived,
                stale_override: flags.stale_override,
                jira_archived: flags.jira_archived,
                removed: flags.removed,
              }
            : r,
        ),
      )
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setFlagBusy(null)
    }
  }

  const statusCounts = useMemo(() => {
    const map = new Map<string, number>()
    sheetRows.forEach((r) => {
      const key = r.status?.trim() || NO_STATUS
      map.set(key, (map.get(key) ?? 0) + 1)
    })
    return new Map([...map].sort((a, b) => {
      const [an, at] = statusRank(a[0])
      const [bn, bt] = statusRank(b[0])
      return an - bn || at.localeCompare(bt)
    }))
  }, [sheetRows])

  useEffect(() => {
    if (status !== ALL_STATUS && !statusCounts.has(status)) setStatus(ALL_STATUS)
  }, [status, statusCounts])

  // NDPs on this sheet, with their status and how many backlogs each carries.
  const ndpOptions = useMemo(() => {
    const map = new Map<string, { count: number; status: string }>()
    sheetRows.forEach((r) => {
      const ndp = r.ndp?.trim() || NO_NDP
      const seen = map.get(ndp)
      map.set(ndp, { count: (seen?.count ?? 0) + 1, status: seen?.status || r.ndp_status || '' })
    })
    // Real NDPs newest (highest number) first, "(no NDP)" last.
    return [...map].sort((a, b) =>
      a[0] === NO_NDP ? 1 : b[0] === NO_NDP ? -1 : b[0].localeCompare(a[0], undefined, { numeric: true }),
    )
  }, [sheetRows])

  useEffect(() => {
    if (ndpFilter !== ALL_NDP && !ndpOptions.some(([n]) => n === ndpFilter)) setNdpFilter(ALL_NDP)
  }, [ndpFilter, ndpOptions])

  const dateFiltered = deployFrom !== '' || deployTo !== ''
  const filtersOn = status !== ALL_STATUS || ndpFilter !== ALL_NDP || dateFiltered

  const visibleRows = useMemo(
    () =>
      sheetRows.filter((r) => {
        if (status !== ALL_STATUS && (r.status?.trim() || NO_STATUS) !== status) return false
        if (ndpFilter !== ALL_NDP && (r.ndp?.trim() || NO_NDP) !== ndpFilter) return false
        if (dateFiltered) {
          // A date range keeps only backlogs whose NDP has a deploy date inside it.
          const d = isoDeployDate(r.ndp_deploy_date)
          if (!d || (deployFrom && d < deployFrom) || (deployTo && d > deployTo)) return false
        }
        return true
      }),
    [sheetRows, status, ndpFilter, dateFiltered, deployFrom, deployTo],
  )

  const clearFilters = () => {
    setStatus(ALL_STATUS)
    setNdpFilter(ALL_NDP)
    setDeployFrom('')
    setDeployTo('')
  }

  const handleEdit = (row: BacklogRow, field: EditableField, value: string) => {
    // Rank is a number and may repeat; anything unparseable clears it back to 0.
    const next = field === 'rank' ? Math.max(0, Math.trunc(Number(value)) || 0) : value
    setRows((prev) =>
      prev.map((r) => (r.sheet === row.sheet && r.key === row.key ? { ...r, [field]: next } : r)),
    )
    setDirty((prev) => new Set(prev).add(`${row.sheet}:${row.key}:${field}`))
  }

  const handleReorder = (keys: string[]) => {
    const position = new Map(keys.map((k, i) => [k, i + 1]))
    setRows((prev) => {
      const moved = new Map(prev.filter((r) => r.sheet === sheet).map((r) => [r.key, r]))
      const ordered = keys
        .map((k) => moved.get(k))
        .filter((r): r is BacklogRow => Boolean(r))
        .map((r) => ({ ...r, rank: position.get(r.key)! }))
      // Drop the reordered rows back into the slots this sheet already occupied.
      let i = 0
      return prev.map((r) => (r.sheet === sheet ? (ordered[i++] ?? r) : r))
    })
    setDirty((prev) => {
      const next = new Set(prev)
      keys.forEach((k) => next.add(`${sheet}:${k}:rank`))
      return next
    })
  }

  const handleSave = async () => {
    if (!editor) return
    setSaving(true)
    setError(null)
    try {
      const saved = await saveSnapshot(kind, quarter, {
        author_email: editor.email,
        based_on_id: detail?.snapshot?.id ?? null,
        rows: rows.map((r) => ({
          sheet: r.sheet,
          key: r.key,
          rank: r.rank,
          developer: r.developer,
          uat_eta: r.uat_eta,
          prod_eta: r.prod_eta,
          comments: r.comments,
          tpm_comment: r.tpm_comment,
          package: r.package,
        })),
      })
      setEditor(null)
      setSaveNote(
        `Saved by ${saved.author_name || saved.author_email} at ${formatSyncTime(saved.created_at)}. ` +
          'The next Update spreadsheet writes these values into the file.',
      )
      await load()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setSaving(false)
    }
  }

  const cancelEdit = () => {
    setEditor(null)
    load()
  }

  const dirtyCount = dirty.size
  const activeSnapshot = detail?.snapshot ?? null

  return (
    <div className="page">
      <div className="toolbar">
        <strong>
          {kind.replace('_', ' + ')} &middot; {quarter}
        </strong>
        <div className="legend">
          {NDP_LEGEND.map((l) => (
            <span key={l.label}>
              <span className={`swatch ${l.cls}`} />
              {l.label}
            </span>
          ))}
        </div>
      </div>

      <div className="tabs sheet-tabs">
        {detail?.sheets.map((s) => (
          <button
            key={s}
            className={`tab ${s === sheet ? 'active' : ''}`}
            onClick={() => setSheet(s)}
          >
            {s}
            <span className="count">{rows.filter((r) => r.sheet === s && !r.removed).length}</span>
          </button>
        ))}
        {detail && (
          <button
            className={`tab ${sheet === STATS_TAB ? 'active' : ''}`}
            onClick={() => {
              if (editing && !window.confirm('Discard the changes you have not saved yet?')) return
              setEditor(null)
              setSheet(STATS_TAB)
            }}
            title="NA and LAC capacity for the quarter: what the team can commit against what is booked"
          >
            Statistics
          </button>
        )}
      </div>

      {sheet === STATS_TAB ? (
        <CapacityPanel kind={kind} quarter={quarter} />
      ) : (
      <>
      <div className="control-bar">
        <div className="control-left">
          <input
            className="search"
            placeholder="Search this sheet..."
            value={globalFilter}
            onChange={(e) => setGlobalFilter(e.target.value)}
          />
          {!editing ? (
            <>
              <button onClick={() => setPromptOpen(true)}>Edit</button>
              <Link
                className="button"
                to={`/reports/${kind}/${quarter}/analyze`}
                title="Upload a circulated Excel copy and merge the parts you want"
              >
                Import spreadsheet
              </Link>
              <Link
                className="button"
                to={`/reports/${kind}/${quarter}/update-file`}
                title="Refresh an old exported report without losing the work done on it"
              >
                Update spreadsheet
              </Link>
            </>
          ) : (
            <div className="edit-bar">
              <span className="badge editing">Editing as {editor!.name || editor!.email}</span>
              <button className="primary" onClick={handleSave} disabled={saving}>
                {saving ? 'Saving...' : 'Save'}
              </button>
              <button onClick={cancelEdit} disabled={saving}>
                Cancel
              </button>
              <span className="muted">
                {dirtyCount ? `${dirtyCount} unsaved change${dirtyCount > 1 ? 's' : ''}` : 'No changes yet'}
              </span>
            </div>
          )}
        </div>

        <div className="control-right">
          {activeSnapshot && (
            <span
              className="muted saved-by"
              title="The table shows live Jira data with the values people last saved"
            >
              Last saved {formatSyncTime(activeSnapshot.created_at)} by{' '}
              {activeSnapshot.author_name || activeSnapshot.author_email}
            </span>
          )}
          <UpdateButton
            lastSync={detail?.report.last_jira_sync_at ?? null}
            status={sync.status}
            error={sync.error}
            warning={detail?.report.last_sync_error ?? null}
            onClick={() => sync.start(kind, quarter)}
          />
        </div>
      </div>

      {error && <div className="error">{error}</div>}
      {saveNote && !error && <div className="notice">{saveNote}</div>}

      <BacklogTable
        rows={visibleRows}
        editing={editing}
        dirty={dirty}
        allowReorder={!filtersOn}
        globalFilter={globalFilter}
        onGlobalFilterChange={setGlobalFilter}
        onEdit={handleEdit}
        onReorder={handleReorder}
        onShowAudit={setAuditRow}
        onFlags={handleFlags}
        busyKey={flagBusy}
        columnOrder={orderDraft ?? savedOrder}
        columnWidths={widths}
        onColumnOrderChange={moveColumns}
        onColumnResize={resizeColumns}
        onResetLayout={
          !orderDraft && (orderSaved || Object.keys(widths).length > 0) ? resetColumns : null
        }
        statusControl={
          <>
            <select
              className="status-select"
              value={status}
              onChange={(e) => setStatus(e.target.value)}
            >
              <option value={ALL_STATUS}>All statuses ({sheetRows.length})</option>
              {[...statusCounts].map(([s, count]) => (
                <option key={s} value={s}>
                  {s} ({count})
                </option>
              ))}
            </select>
            <select
              className="status-select"
              value={ndpFilter}
              onChange={(e) => setNdpFilter(e.target.value)}
              title="Show the backlogs of one NDP"
            >
              <option value={ALL_NDP}>All NDPs ({ndpOptions.length})</option>
              {ndpOptions.map(([ndp, info]) => (
                <option key={ndp} value={ndp}>
                  {ndp}
                  {info.status && ndp !== NO_NDP ? ` - ${info.status}` : ''} ({info.count})
                </option>
              ))}
            </select>
            <span className="date-range" title="NDP Deploy Date range; backlogs without a deploy date are hidden while it is set">
              <span className="muted">Deploy date</span>
              <input
                type="date"
                value={deployFrom}
                max={deployTo || undefined}
                onChange={(e) => setDeployFrom(e.target.value)}
                aria-label="NDP Deploy Date from"
              />
              <span className="muted">to</span>
              <input
                type="date"
                value={deployTo}
                min={deployFrom || undefined}
                onChange={(e) => setDeployTo(e.target.value)}
                aria-label="NDP Deploy Date to"
              />
            </span>
            {filtersOn && (
              <>
                <span className="muted">
                  {visibleRows.length} of {sheetRows.length}
                </span>
                <button onClick={clearFilters}>Clear filters</button>
              </>
            )}
            {editing && (
              <span className="muted">
                Remove and the stale tag apply at once, for everyone.
              </span>
            )}
            {(removedCount > 0 || showRemoved) && (
              <label className="muted show-removed">
                <input
                  type="checkbox"
                  checked={showRemoved}
                  onChange={(e) => setShowRemoved(e.target.checked)}
                />{' '}
                Show removed ({removedCount})
              </label>
            )}
          </>
        }
        exportHref={exportUrl(
          kind,
          quarter,
          activeSnapshot?.id ?? null,
          sheet,
          status === ALL_STATUS ? undefined : status,
          {
            ndp: ndpFilter === ALL_NDP ? undefined : ndpFilter,
            deployFrom: deployFrom || undefined,
            deployTo: deployTo || undefined,
          },
        )}
        exportLabel={`Download ${sheet}${filtersOn ? ' with the filters shown' : ''} as the table shows it`}
        // Every region sheet in one workbook, which is what the Analyzer and the
        // Updater need to cover more than the tab you happen to be looking at.
        exportAllHref={exportUrl(kind, quarter, activeSnapshot?.id ?? null)}
        exportAllLabel={`Download all ${detail?.sheets.length ?? 0} region sheets in one workbook, for sharing or for the Analyzer and Updater`}
      />
      </>
      )}

      {promptOpen && (
        <IdentityPrompt
          onCancel={() => setPromptOpen(false)}
          onIdentified={(user) => {
            setPromptOpen(false)
            setSaveNote(null)
            setEditor(user)
          }}
        />
      )}

      {orderDraft && (
        <div
          className="layout-popup"
          role="dialog"
          aria-modal="false"
          aria-labelledby="layout-popup-title"
        >
          <strong id="layout-popup-title">Save this column order?</strong>
          <p>
            You moved columns. Saving makes this the order for everyone: this dashboard,
            Excel exports and the next Update spreadsheet. You can keep moving columns
            before you decide.
          </p>
          <div className="layout-popup-actions">
            <button className="primary" onClick={saveOrder} disabled={orderBusy}>
              {orderBusy ? 'Saving...' : 'Save order'}
            </button>
            <button onClick={() => setOrderDraft(null)} disabled={orderBusy}>
              Discard
            </button>
          </div>
        </div>
      )}

      {auditRow && <AuditDrawer row={auditRow} onClose={() => setAuditRow(null)} />}
    </div>
  )
}
