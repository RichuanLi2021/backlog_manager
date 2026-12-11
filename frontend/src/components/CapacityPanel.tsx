import { useCallback, useEffect, useMemo, useState } from 'react'

import { getCapacity, resetCapacity, saveCapacity } from '../api'
import { formatSyncTime } from '../ndp'
import type { CapacitySettings, CapacityView, UserInfo } from '../types'
import IdentityPrompt from './IdentityPrompt'

// Categorical slots 1 and 2 of the validated chart palette (NA, LAC); a region
// keeps its colour whatever else is on screen. Unbooked capacity is a recessive neutral.
const REGION_COLORS: Record<string, string> = { NA: '#2a78d6', LAC: '#eb6834' }
const EXTRA_COLORS = ['#1baf7a', '#eda100', '#e87ba4']
const FREE_COLOR = '#e4e2dd'
const OVER_COLOR = '#d03b3b'

const FIELDS: { key: keyof CapacitySettings; label: string; unit: string; step: number }[] = [
  { key: 'developers', label: 'Developers', unit: 'people', step: 1 },
  { key: 'hours_per_day', label: 'Hours a day', unit: 'h', step: 0.5 },
  { key: 'days_per_week', label: 'Days a week', unit: 'days', step: 0.5 },
  { key: 'weeks_per_month', label: 'Weeks a month', unit: 'weeks', step: 0.5 },
  { key: 'months', label: 'Months', unit: 'months', step: 1 },
  { key: 'efficiency', label: 'Efficiency', unit: '%', step: 1 },
]

const hours = (n: number) => `${Math.round(n).toLocaleString()} h`
const pct = (part: number, whole: number) => (whole > 0 ? `${Math.round((part / whole) * 100)}%` : '-')

function compute(s: CapacitySettings) {
  const gross = s.developers * s.hours_per_day * s.days_per_week * s.weeks_per_month * s.months
  return { gross, capacity: gross * s.efficiency }
}

interface Slice {
  id: string
  label: string
  value: number
  color: string
  detail: string
}

/** A point on the circle, angle in turns from 12 o'clock, clockwise. */
function at(cx: number, cy: number, r: number, turns: number): [number, number] {
  const a = turns * 2 * Math.PI - Math.PI / 2
  return [cx + r * Math.cos(a), cy + r * Math.sin(a)]
}

function Pie({ slices, total, caption }: { slices: Slice[]; total: number; caption: string }) {
  const [hover, setHover] = useState<string | null>(null)
  const size = 260
  const c = size / 2
  const r = c - 8
  const shown = slices.filter((s) => s.value > 0)
  let start = 0

  return (
    <div className="pie-wrap">
      <svg
        className="pie"
        viewBox={`0 0 ${size} ${size}`}
        role="img"
        aria-label={caption}
        onMouseLeave={() => setHover(null)}
      >
        {total <= 0 || shown.length === 0 ? (
          <circle cx={c} cy={c} r={r} fill={FREE_COLOR} />
        ) : (
          shown.map((s) => {
            const share = s.value / total
            const from = start
            start += share
            const lifted = hover === s.id
            const radius = lifted ? r + 4 : r
            const shape =
              share >= 0.9999 ? (
                <circle cx={c} cy={c} r={radius} />
              ) : (
                (() => {
                  const [x1, y1] = at(c, c, radius, from)
                  const [x2, y2] = at(c, c, radius, from + share)
                  const large = share > 0.5 ? 1 : 0
                  return <path d={`M${c},${c} L${x1},${y1} A${radius},${radius} 0 ${large} 1 ${x2},${y2} Z`} />
                })()
              )
            const [lx, ly] = at(c, c, r * 0.62, from + share / 2)
            return (
              <g
                key={s.id}
                fill={s.color}
                stroke="#ffffff"
                strokeWidth={2}
                strokeLinejoin="round"
                onMouseEnter={() => setHover(s.id)}
                opacity={hover && !lifted ? 0.55 : 1}
              >
                {shape}
                {share >= 0.07 && (
                  <text
                    x={lx}
                    y={ly}
                    className={`pie-label ${s.color === FREE_COLOR ? 'dark' : ''}`}
                    textAnchor="middle"
                    dominantBaseline="central"
                    stroke="none"
                  >
                    {Math.round(share * 100)}%
                  </text>
                )}
              </g>
            )
          })
        )}
      </svg>
      {hover && (
        <div className="pie-tip" role="status">
          {(() => {
            const s = slices.find((x) => x.id === hover)!
            return (
              <>
                <strong>{s.label}</strong>
                <span>{hours(s.value)}</span>
                <span className="muted">{s.detail}</span>
              </>
            )
          })()}
        </div>
      )}
      <div className="muted pie-caption">{caption}</div>
    </div>
  )
}

export default function CapacityPanel({ kind, quarter }: { kind: string; quarter: string }) {
  const [view, setView] = useState<CapacityView | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [editor, setEditor] = useState<UserInfo | null>(null)
  const [promptOpen, setPromptOpen] = useState(false)
  const [draft, setDraft] = useState<CapacitySettings | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try {
      setView(await getCapacity(kind, quarter))
      setError(null)
    } catch (e) {
      setError((e as Error).message)
    }
  }, [kind, quarter])

  useEffect(() => {
    load()
  }, [load])

  const settings = draft ?? view?.settings ?? null
  const totals = useMemo(() => (settings ? compute(settings) : null), [settings])

  if (error && !view) return <div className="error">{error}</div>
  if (!view || !settings || !totals) return <div className="muted">Loading capacity...</div>

  const capacity = totals.capacity
  const committed = view.committed_hours
  const remaining = capacity - committed
  const over = remaining < 0

  const colorOf = (region: string, i: number) =>
    REGION_COLORS[region] ?? EXTRA_COLORS[i % EXTRA_COLORS.length]
  const slices: Slice[] = view.regions.map((r, i) => ({
    id: r.region,
    label: `${r.region} booked`,
    value: r.est_hours,
    color: colorOf(r.region, i),
    detail: `${r.backlogs} backlogs, ${pct(r.est_hours, capacity)} of capacity`,
  }))
  if (!over) {
    slices.push({
      id: 'free',
      label: 'Still to commit',
      value: remaining,
      color: FREE_COLOR,
      detail: `${pct(remaining, capacity)} of capacity`,
    })
  }
  const pieTotal = over ? committed : capacity
  const caption = over
    ? `Booked hours exceed capacity, so the pie splits the ${hours(committed)} booked.`
    : `Share of the ${hours(capacity)} committable this quarter.`

  const startEdit = () => {
    if (editor) setDraft({ ...view.settings })
    else setPromptOpen(true)
  }

  const save = async () => {
    if (!editor || !draft) return
    setBusy(true)
    try {
      setView(await saveCapacity(kind, quarter, editor.email, draft))
      setDraft(null)
      setError(null)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const reset = async () => {
    if (!editor) return
    setBusy(true)
    try {
      setView(await resetCapacity(kind, quarter, editor.email))
      setDraft(null)
      setError(null)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const setField = (key: keyof CapacitySettings, raw: string) => {
    const n = Number(raw)
    if (Number.isNaN(n)) return
    setDraft((d) => (d ? { ...d, [key]: key === 'efficiency' ? n / 100 : n } : d))
  }

  const source = view.saved
    ? `Plan for ${quarter}${view.updated_by ? `, set by ${view.updated_by}` : ''}${
        view.updated_at ? ` on ${formatSyncTime(view.updated_at)}` : ''
      }`
    : view.inherited_from
      ? `Carried over from the ${view.inherited_from} plan`
      : 'Default plan: 7 developers at 80%'
  const unestimated = view.regions.reduce((n, r) => n + r.unestimated, 0)

  return (
    <div className="capacity">
      {error && <div className="error">{error}</div>}

      <div className="stat-tiles">
        <div className="stat-tile">
          <span className="stat-label">Capacity to commit</span>
          <span className="stat-value">{hours(capacity)}</span>
          <span className="muted">
            {hours(totals.gross)} at {Math.round(settings.efficiency * 100)}%
          </span>
        </div>
        <div className="stat-tile">
          <span className="stat-label">Booked (Est h)</span>
          <span className="stat-value">{hours(committed)}</span>
          <span className="muted">{pct(committed, capacity)} of capacity</span>
        </div>
        <div className={`stat-tile ${over ? 'over' : ''}`}>
          <span className="stat-label">{over ? 'Over capacity' : 'Left to commit'}</span>
          <span className="stat-value">
            {over && <span aria-hidden="true">&#9888; </span>}
            {hours(Math.abs(remaining))}
          </span>
          <span className="muted">
            {over ? 'more booked than the team can deliver' : `${pct(remaining, capacity)} of capacity`}
          </span>
        </div>
      </div>

      <div className="capacity-body">
        <div className="card capacity-chart">
          <h3>
            {kind.replace('_', ' + ')} {quarter}: capacity vs booked
          </h3>
          <div className="pie-row">
            <Pie slices={slices} total={pieTotal} caption={caption} />
            <ul className="pie-legend">
              {slices.map((s) => (
                <li key={s.id}>
                  <span className="swatch" style={{ background: s.color }} />
                  <span className="legend-name">{s.label}</span>
                  <span className="legend-value">{hours(s.value)}</span>
                </li>
              ))}
              {over && (
                <li className="legend-over">
                  <span className="swatch" style={{ background: OVER_COLOR }} />
                  <span className="legend-name">&#9888; Over capacity</span>
                  <span className="legend-value">{hours(-remaining)}</span>
                </li>
              )}
            </ul>
          </div>

          <table className="capacity-table">
            <thead>
              <tr>
                <th>Region</th>
                <th>Backlogs</th>
                <th>Est h booked</th>
                <th>Share of capacity</th>
                <th>Not estimated</th>
              </tr>
            </thead>
            <tbody>
              {view.regions.map((r, i) => (
                <tr key={r.region}>
                  <td>
                    <span className="swatch" style={{ background: colorOf(r.region, i) }} />
                    {r.region}
                  </td>
                  <td>{r.backlogs}</td>
                  <td>{hours(r.est_hours)}</td>
                  <td>{pct(r.est_hours, capacity)}</td>
                  <td>{r.unestimated || ''}</td>
                </tr>
              ))}
              <tr className="total">
                <td>Total</td>
                <td>{view.regions.reduce((n, r) => n + r.backlogs, 0)}</td>
                <td>{hours(committed)}</td>
                <td>{pct(committed, capacity)}</td>
                <td>{unestimated || ''}</td>
              </tr>
              <tr>
                <td colSpan={2}>{over ? 'Over capacity' : 'Left to commit'}</td>
                <td>{hours(Math.abs(remaining))}</td>
                <td>{pct(Math.abs(remaining), capacity)}</td>
                <td />
              </tr>
            </tbody>
          </table>
          {unestimated > 0 && (
            <div className="muted">
              {unestimated} backlog{unestimated > 1 ? 's have' : ' has'} no Est h yet and count as 0 h.
            </div>
          )}
        </div>

        <div className="card capacity-calc">
          <h3>How capacity is calculated</h3>
          <div className="muted">{draft ? 'Editing: changes apply when you save.' : source}</div>

          <div className="calc-grid">
            {FIELDS.map((f) => {
              const value = f.key === 'efficiency' ? settings[f.key] * 100 : settings[f.key]
              return (
                <label key={f.key} className="calc-field">
                  <span>{f.label}</span>
                  {draft ? (
                    <input
                      type="number"
                      min={0}
                      max={f.key === 'efficiency' ? 100 : undefined}
                      step={f.step}
                      value={Number(value.toFixed(2))}
                      onChange={(e) => setField(f.key, e.target.value)}
                    />
                  ) : (
                    <strong>{Number(value.toFixed(2))}</strong>
                  )}
                  <span className="muted">{f.unit}</span>
                </label>
              )
            })}
          </div>

          <div className="formula">
            {settings.developers} &times; {settings.hours_per_day} h &times; {settings.days_per_week} days
            &times; {settings.weeks_per_month} weeks &times; {settings.months} months ={' '}
            <strong>{hours(totals.gross)}</strong>
            <br />
            {hours(totals.gross)} &times; {Math.round(settings.efficiency * 100)}% ={' '}
            <strong>{hours(capacity)}</strong> committable
            <div className="muted">
              The rest allows for holidays and sick days. Booked hours are the Est h of the
              backlogs on the region sheets, leaving out stale and removed ones.
            </div>
          </div>

          <div className="edit-bar">
            {draft ? (
              <>
                <button className="primary" onClick={save} disabled={busy}>
                  {busy ? 'Saving...' : `Save ${quarter} plan`}
                </button>
                <button onClick={() => setDraft(null)} disabled={busy}>
                  Cancel
                </button>
              </>
            ) : (
              <>
                <button onClick={startEdit}>Edit calculation</button>
                {view.saved && editor && (
                  <button onClick={reset} disabled={busy} title="Use the previous quarter's plan or the default again">
                    Reset
                  </button>
                )}
              </>
            )}
          </div>
        </div>
      </div>

      {promptOpen && (
        <IdentityPrompt
          onCancel={() => setPromptOpen(false)}
          onIdentified={(user) => {
            setPromptOpen(false)
            setEditor(user)
            setDraft({ ...view.settings })
          }}
        />
      )}
    </div>
  )
}
