import {
  DndContext,
  KeyboardSensor,
  MeasuringStrategy,
  PointerSensor,
  closestCenter,
  useSensor,
  useSensors,
  type DragEndEvent,
} from '@dnd-kit/core'
import { restrictToVerticalAxis } from '@dnd-kit/modifiers'
import {
  SortableContext,
  arrayMove,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'
import {
  columnFilteringFeature,
  createColumnHelper,
  createFilteredRowModel,
  createSortedRowModel,
  filterFn_includesString,
  globalFilteringFeature,
  rowSortingFeature,
  sortFn_alphanumeric,
  sortFn_basic,
  tableFeatures,
  useTable,
  type SortingState,
} from '@tanstack/react-table'
import { useMemo, useRef, useState, type KeyboardEvent, type MouseEvent, type ReactNode } from 'react'

import EditableCell from './EditableCell'
import { backlogStatusClass } from '../backlogStatus'
import { ndpStatusClass } from '../ndp'
import type { BacklogFlagsPatch, BacklogRow, EditableField } from '../types'

interface ColumnSpec {
  id: keyof BacklogRow
  header: string
  wide?: boolean
  editField?: EditableField
  numeric?: boolean
}

// The default order and every column's display settings. The order shown follows the
// saved column order, which exports and the Updater follow too. Widths are only a view
// setting of this browser.
export const COLUMNS: ColumnSpec[] = [
  { id: 'rank', header: 'Rank', numeric: true, editField: 'rank' },
  { id: 'release', header: 'Release' },
  { id: 'release_title', header: 'Release Title', wide: true },
  { id: 'ndp', header: 'NDP' },
  { id: 'ndp_status', header: 'NDP Status' },
  { id: 'uat_eta', header: 'UAT ETA', editField: 'uat_eta' },
  { id: 'prod_eta', header: 'PROD ETA', editField: 'prod_eta' },
  { id: 'ndp_deploy_date', header: 'NDP Deploy Date' },
  { id: 'project_info', header: 'Project Info' },
  { id: 'priority', header: 'Priority' },
  { id: 'key', header: 'Backlog Key' },
  { id: 'developer', header: 'Developer', editField: 'developer' },
  { id: 'summary', header: 'Summary', wide: true },
  { id: 'labels', header: 'Labels' },
  { id: 'req_qtr', header: 'Req Qtr' },
  { id: 'approved_qtr', header: 'Approved Qtr' },
  { id: 'status', header: 'Status' },
  { id: 'assignee', header: 'Assignee' },
  { id: 'package', header: 'Package', editField: 'package' },
  { id: 'biz_domain', header: 'Biz Domain' },
  { id: 'backlog_source', header: 'Backlog Source' },
  { id: 'est_h', header: 'Est h', numeric: true },
  { id: 'spent_h', header: 'Spent h', numeric: true },
  // Same order as the team's spreadsheet: IT Comment is the original Comments field.
  { id: 'comments', header: 'IT Comment', wide: true, editField: 'comments' },
  { id: 'tpm_comment', header: 'TPM Comment', wide: true, editField: 'tpm_comment' },
]

const features = tableFeatures({
  rowSortingFeature,
  sortedRowModel: createSortedRowModel(),
  sortFns: { alphanumeric: sortFn_alphanumeric, basic: sortFn_basic },
  columnFilteringFeature,
  globalFilteringFeature,
  filteredRowModel: createFilteredRowModel(),
  filterFns: { includesString: filterFn_includesString },
})

const helper = createColumnHelper<typeof features, BacklogRow>()

export const MIN_WIDTH = 40
export const MAX_WIDTH = 900

/** A column's width before anyone resizes it, in px. */
export function defaultWidth(col: ColumnSpec): number {
  if (col.id === 'key') return 190
  if (col.wide) return 280
  if (col.numeric) return 86
  return 124
}

const clampWidth = (px: number) => Math.round(Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, px)))

/** COLUMNS in the given order; anything the order leaves out keeps its default place. */
export function orderColumns(order?: string[] | null): ColumnSpec[] {
  if (!order?.length) return COLUMNS
  const byId = new Map(COLUMNS.map((c) => [c.id as string, c]))
  const out = order.map((id) => byId.get(id)).filter((c): c is ColumnSpec => Boolean(c))
  COLUMNS.forEach((c, i) => {
    if (out.includes(c)) return
    const before = COLUMNS.slice(0, i).reverse().find((p) => out.includes(p))
    out.splice(before ? out.indexOf(before) + 1 : 0, 0, c)
  })
  return out
}

function buildColumns(specs: ColumnSpec[]) {
  return helper.columns(
    specs.map((col) =>
      helper.accessor((row: BacklogRow) => row[col.id], {
        id: col.id,
        header: col.header,
        sortFn: col.numeric ? 'basic' : 'alphanumeric',
      }),
    ),
  )
}

const EMPTY: BacklogRow[] = []

interface Props {
  rows: BacklogRow[]
  editing: boolean
  dirty: Set<string>
  allowReorder: boolean
  globalFilter: string
  onGlobalFilterChange: (value: string) => void
  onEdit: (row: BacklogRow, field: EditableField, value: string) => void
  onReorder: (keys: string[]) => void
  onShowAudit: (row: BacklogRow) => void
  /** Remove / restore a backlog, or set its stale tag; offered while editing. */
  onFlags?: (row: BacklogRow, patch: BacklogFlagsPatch) => void
  /** Key of the row whose flags are being saved. */
  busyKey?: string | null
  /** Column order to show (field names): the saved one, or a change not saved yet. */
  columnOrder?: string[] | null
  /** Column widths in px for the columns resized in this browser; the rest use defaultWidth. */
  columnWidths?: Record<string, number> | null
  /** Called after a column is dragged to a new place: a change to the shared order. */
  onColumnOrderChange?: (order: string[]) => void
  /** Called after a column is resized: a view setting only, never saved for everyone. */
  onColumnResize?: (widths: Record<string, number>) => void
  /** Offered when a saved layout exists: go back to the standard columns. */
  onResetLayout?: (() => void) | null
  statusControl: ReactNode
  exportHref: string
  exportLabel: string
  exportAllHref: string
  exportAllLabel: string
}

function Row({
  row,
  editing,
  dragEnabled,
  dirty,
  onEdit,
  onShowAudit,
  onFlags,
  busy,
  specs,
}: {
  specs: ColumnSpec[]
  row: BacklogRow
  editing: boolean
  dragEnabled: boolean
  dirty: Set<string>
  onEdit: Props['onEdit']
  onShowAudit: Props['onShowAudit']
  onFlags?: Props['onFlags']
  busy: boolean
}) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id: row.key,
    disabled: !dragEnabled,
  })

  return (
    <tr
      ref={setNodeRef}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      className={`${isDragging ? 'dragging' : ''} ${row.archived || row.removed ? 'archived' : ''}`}
    >
      <td
        className={`drag${dragEnabled ? ' active' : ''}`}
        title={
          editing
            ? dragEnabled
              ? 'Drag to reorder, or type a number in Rank'
              : 'Clear the sort and filter to reorder'
            : 'Click Edit to reorder'
        }
        {...attributes}
        {...listeners}
      >
        {dragEnabled ? '\u22ee\u22ee' : ''}
      </td>
      {specs.map((col) => {
        const value = row[col.id]
        if (col.editField) {
          return (
            <EditableCell
              key={col.id}
              value={String(value ?? '')}
              editing={editing}
              changed={dirty.has(`${row.sheet}:${row.key}:${col.editField}`)}
              numeric={col.numeric}
              onCommit={(next) => onEdit(row, col.editField!, next)}
            />
          )
        }
        if (col.id === 'ndp_status') {
          return (
            <td key={col.id} className={ndpStatusClass(String(value))}>
              {String(value ?? '')}
            </td>
          )
        }
        if (col.id === 'status') {
          return (
            <td key={col.id} className={backlogStatusClass(String(value ?? ''))}>
              {String(value ?? '')}
            </td>
          )
        }
        if (col.id === 'key') {
          return (
            <td key={col.id} className="key-cell">
              <a
                href="#"
                onClick={(e) => {
                  e.preventDefault()
                  onShowAudit(row)
                }}
              >
                {row.key}
              </a>
              {row.removed && <span className="badge removed">removed</span>}
              {row.archived && (
                <span
                  className="badge stale tag-chip"
                  title={
                    row.stale_override
                      ? 'Marked stale by hand'
                      : 'Jira no longer returns it' + (editing ? '' : '. Click Edit to clear the tag.')
                  }
                >
                  stale
                  {editing && onFlags && (
                    <button
                      className="chip-x"
                      disabled={busy}
                      onClick={() =>
                        // Taking off a tag set by hand hands the call back to Jira.
                        onFlags(row, row.stale_override ? { follow_jira: true } : { stale: false })
                      }
                      aria-label={`Remove the stale tag from ${row.key}`}
                      title="Remove the stale tag: treat it as a live backlog"
                    >
                      &times;
                    </button>
                  )}
                </span>
              )}
              {!row.archived && row.stale_override === false && (
                <span className="muted small" title="Jira dropped it; kept live by hand">
                  {' '}
                  kept live
                </span>
              )}
              {editing && onFlags && (
                <span className="row-actions">
                  {!row.archived && !row.removed && (
                    <button
                      className="link-button"
                      disabled={busy}
                      onClick={() =>
                        onFlags(row, row.stale_override === false ? { follow_jira: true } : { stale: true })
                      }
                      title="Tag it stale: not booked on Statistics, and the Updater leaves its row alone"
                    >
                      + stale
                    </button>
                  )}
                  {row.removed ? (
                    <button
                      className="link-button"
                      disabled={busy}
                      onClick={() => onFlags(row, { removed: false })}
                      title="Put it back on the report"
                    >
                      Restore
                    </button>
                  ) : (
                    <button
                      className="link-button danger-link"
                      disabled={busy}
                      onClick={() => onFlags(row, { removed: true })}
                      title="Take it off the report: hidden from this list, exports, the Updater and Statistics"
                    >
                      Remove
                    </button>
                  )}
                </span>
              )}
            </td>
          )
        }
        return (
          <td key={col.id} className={col.wide ? 'wide' : undefined} title={String(value ?? '')}>
            {String(value ?? '')}
          </td>
        )
      })}
    </tr>
  )
}

export default function BacklogTable({
  rows,
  editing,
  dirty,
  allowReorder,
  globalFilter,
  onGlobalFilterChange,
  onEdit,
  onReorder,
  onShowAudit,
  onFlags,
  busyKey,
  columnOrder,
  columnWidths,
  onColumnOrderChange,
  onColumnResize,
  onResetLayout,
  statusControl,
  exportHref,
  exportLabel,
  exportAllHref,
  exportAllLabel,
}: Props) {
  const [sorting, setSorting] = useState<SortingState>([])
  const [dragging, setDragging] = useState<string | null>(null)
  const [dropAt, setDropAt] = useState<number | null>(null)
  // Widths while a resize is under way, so the column follows the mouse smoothly.
  const [liveWidths, setLiveWidths] = useState<Record<string, number> | null>(null)
  const resizing = useRef(false)
  // A resize ends with a mouseup over the header, which would also count as a click
  // and sort the column; this swallows that one click.
  const swallowClick = useRef(false)

  const orderKey = (columnOrder ?? []).join(',')
  const specs = useMemo(() => orderColumns(orderKey ? orderKey.split(',') : null), [orderKey])
  const columns = useMemo(() => buildColumns(specs), [specs])
  const canArrange = Boolean(onColumnOrderChange)
  const canResize = Boolean(onColumnResize)

  const ids = specs.map((c) => c.id as string)
  const savedWidths = columnWidths ?? {}
  const widthOf = (spec: ColumnSpec) =>
    liveWidths?.[spec.id] ?? savedWidths[spec.id] ?? defaultWidth(spec)
  const tableWidth = 34 + specs.reduce((sum, spec) => sum + widthOf(spec), 0)

  const move = (id: string, to: number) => {
    const from = ids.indexOf(id)
    if (!onColumnOrderChange || from < 0 || to < 0 || to >= ids.length || from === to) return
    const next = [...ids]
    next.splice(from, 1)
    next.splice(to, 0, id)
    onColumnOrderChange(next)
  }

  const setWidth = (id: string, px: number | null) => {
    if (!onColumnResize) return
    const next = { ...savedWidths }
    if (px === null) delete next[id]
    else next[id] = clampWidth(px)
    onColumnResize(next)
  }

  const startResize = (e: MouseEvent, spec: ColumnSpec) => {
    if (!onColumnResize) return
    e.preventDefault()
    e.stopPropagation()
    resizing.current = true
    const startX = e.clientX
    const start = widthOf(spec)
    let latest = start
    const follow = (ev: globalThis.MouseEvent) => {
      latest = clampWidth(start + ev.clientX - startX)
      setLiveWidths((prev) => ({ ...(prev ?? {}), [spec.id]: latest }))
    }
    const stop = () => {
      window.removeEventListener('mousemove', follow)
      window.removeEventListener('mouseup', stop)
      document.body.classList.remove('col-resizing')
      resizing.current = false
      swallowClick.current = true
      window.setTimeout(() => (swallowClick.current = false), 0)
      setLiveWidths(null)
      if (latest !== start) setWidth(spec.id, latest)
    }
    document.body.classList.add('col-resizing')
    window.addEventListener('mousemove', follow)
    window.addEventListener('mouseup', stop)
  }

  /** Keyboard: Enter sorts, Alt+arrows move the column, Alt+Shift+arrows resize it. */
  const headerKeys = (e: KeyboardEvent, spec: ColumnSpec, i: number, sort: (e: unknown) => void) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault()
      sort(e)
      return
    }
    if (!e.altKey || (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight')) return
    e.preventDefault()
    const step = e.key === 'ArrowLeft' ? -1 : 1
    if (e.shiftKey) setWidth(spec.id, widthOf(spec) + step * 16)
    else move(spec.id, i + step)
  }

  const table = useTable({
    features,
    columns,
    data: rows.length ? rows : EMPTY,
    getRowId: (r: BacklogRow) => r.key,
    globalFilterFn: 'includesString',
    state: { sorting, globalFilter },
    onSortingChange: setSorting,
    onGlobalFilterChange,
  })

  const visibleRows = useMemo(
    () => table.getRowModel().rows.map((r) => r.original),
    [table, sorting, globalFilter, rows],
  )

  // Reordering only makes sense while every row is visible in its stored order.
  const canDrag = editing && allowReorder && sorting.length === 0 && globalFilter.trim() === ''

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  )

  const handleDragEnd = (event: DragEndEvent) => {
    const { active, over } = event
    if (!over || active.id === over.id) return
    const keys = visibleRows.map((r) => r.key)
    const from = keys.indexOf(String(active.id))
    const to = keys.indexOf(String(over.id))
    if (from < 0 || to < 0) return
    onReorder(arrayMove(keys, from, to))
  }

  return (
    <>
      <div className="table-status">
        {statusControl}
        {sorting.length > 0 && (
          <button onClick={() => setSorting([])}>
            Clear sort{editing ? ' (enables reorder)' : ''}
          </button>
        )}
        {editing && !canDrag && (
          <span className="muted">
            Reordering is off while the table is sorted, searched or filtered
          </span>
        )}
        {/* All tabs is the default, because a workbook missing half its region
            sheets is the wrong thing to share or to feed back in. */}
        {onResetLayout && (
          <button
            onClick={onResetLayout}
            title="Put every column back in its standard place and width, for everyone"
          >
            Reset columns
          </button>
        )}
        <a className="button export primary-link" href={exportAllHref} title={exportAllLabel}>
          Export to Excel (all tabs)
        </a>
        <a className="button" href={exportHref} title={exportLabel}>
          This tab only
        </a>
      </div>

      <div className="table-wrap">
        <DndContext
          sensors={sensors}
          collisionDetection={closestCenter}
          modifiers={[restrictToVerticalAxis]}
          // Rows vary in height and the container scrolls, so cached rectangles from
          // drag start put the drop in the wrong place. Re-measure as rows shift.
          measuring={{ droppable: { strategy: MeasuringStrategy.Always } }}
          autoScroll={{ threshold: { x: 0, y: 0.2 } }}
          onDragEnd={handleDragEnd}
        >
          <table className="grid layout-grid" style={{ width: tableWidth }}>
            <colgroup>
              <col style={{ width: 34 }} />
              {specs.map((spec) => (
                <col key={spec.id} style={{ width: widthOf(spec) }} />
              ))}
            </colgroup>
            <thead>
              {table.getHeaderGroups().map((group) => (
                <tr key={group.id}>
                  <th className="drag-head" />
                  {group.headers.map((header, i) => {
                    const spec = specs[i]
                    const title = String(header.column.columnDef.header)
                    const sorted = header.column.getIsSorted() as 'asc' | 'desc' | false
                    const sort = header.column.getToggleSortingHandler()
                    return (
                      <th
                        key={header.id}
                        className={[
                          'col-head',
                          dragging === header.id ? 'dragging-col' : '',
                          dragging && dragging !== header.id && dropAt === i
                            ? ids.indexOf(dragging) < i
                              ? 'drop-after'
                              : 'drop-before'
                            : '',
                        ]
                          .filter(Boolean)
                          .join(' ')}
                        tabIndex={0}
                        aria-sort={sorted === 'asc' ? 'ascending' : sorted === 'desc' ? 'descending' : 'none'}
                        draggable={canArrange}
                        onDragStart={(e) => {
                          if (resizing.current) {
                            e.preventDefault()
                            return
                          }
                          setDragging(header.id)
                          e.dataTransfer.effectAllowed = 'move'
                          e.dataTransfer.setData('text/plain', header.id)
                        }}
                        onDragEnd={() => {
                          setDragging(null)
                          setDropAt(null)
                        }}
                        onDragOver={(e) => {
                          if (!dragging) return
                          e.preventDefault()
                          if (dropAt !== i) setDropAt(i)
                        }}
                        onDrop={(e) => {
                          e.preventDefault()
                          if (dragging) move(dragging, i)
                          setDragging(null)
                          setDropAt(null)
                        }}
                        onClick={(e) => {
                          if (swallowClick.current) return
                          sort?.(e)
                        }}
                        onKeyDown={(e) => headerKeys(e, spec, i, (ev) => sort?.(ev))}
                        title={[
                          `${title}: click to sort`,
                          canArrange ? 'drag to move (Alt+arrows)' : '',
                          canResize ? 'drag the right edge to resize (Alt+Shift+arrows)' : '',
                        ]
                          .filter(Boolean)
                          .join(', ')}
                      >
                        <span className="col-head-inner">
                          {canArrange && (
                            <span className="col-grip" aria-hidden="true">
                              &#8801;
                            </span>
                          )}
                          <span className="col-title">{title}</span>
                          <span className={`sort-icon${sorted ? ' on' : ''}`} aria-hidden="true">
                            {sorted === 'asc' ? '\u25b2' : sorted === 'desc' ? '\u25bc' : '\u21c5'}
                          </span>
                        </span>
                        {canResize && (
                          <span
                            className={`col-resize${liveWidths?.[spec.id] ? ' active' : ''}`}
                            onMouseDown={(e) => startResize(e, spec)}
                            onClick={(e) => e.stopPropagation()}
                            onDoubleClick={(e) => {
                              e.stopPropagation()
                              setWidth(spec.id, null)
                            }}
                            title="Drag to resize (this browser only); double-click for the default width"
                            aria-hidden="true"
                          />
                        )}
                      </th>
                    )
                  })}
                </tr>
              ))}
            </thead>
            <tbody>
              <SortableContext
                items={visibleRows.map((r) => r.key)}
                strategy={verticalListSortingStrategy}
              >
                {visibleRows.map((row) => (
                  <Row
                    key={row.key}
                    row={row}
                    editing={editing}
                    dragEnabled={canDrag}
                    dirty={dirty}
                    onEdit={onEdit}
                    onShowAudit={onShowAudit}
                    onFlags={onFlags}
                    busy={busyKey === row.key}
                    specs={specs}
                  />
                ))}
              </SortableContext>
            </tbody>
          </table>
        </DndContext>
      </div>
    </>
  )
}
