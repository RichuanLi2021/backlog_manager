import { ndpStatusClass } from './ndp'

// Backlog statuses carry their place in the Jira workflow as a number: "70-InCoding".
// Colours follow that number, so a renamed status keeps its colour. NDP statuses have
// no number and are coloured in ndp.ts. Excel uses the same colours: BACKLOG_FILLS in
// backend/app/services/excel_export.py.
const STAGE_CLASS: Record<number, string> = {
  10: 'bs-grey', // just created, needs review
  20: 'bs-orange',
  30: 'bs-orange',
  40: 'bs-blue',
  50: 'bs-blue',
  60: 'bs-blue',
  70: 'bs-red',
  80: 'bs-yellow',
  90: 'bs-blue',
  95: 'bs-green',
  99: 'bs-blue', // on hold
  100: 'bs-green',
}

function stageOf(status: string): number | null {
  const match = /^\s*(\d+)\s*-/.exec(status ?? '')
  return match ? Number(match[1]) : null
}

export function backlogStatusClass(status: string): string {
  const stage = stageOf(status)
  return stage == null ? '' : (STAGE_CLASS[stage] ?? '')
}

/** For lists that hold either kind of status. */
export function anyStatusClass(status: string): string {
  return backlogStatusClass(status) || ndpStatusClass(status)
}

/** Items split by status in workflow order (10, 20, ... 100); unnumbered statuses last. */
export function groupByBacklogStatus<T extends { status: string }>(
  items: T[],
): { status: string; items: T[] }[] {
  const groups = new Map<string, T[]>()
  for (const item of items) {
    const status = item.status?.trim() ?? ''
    const group = groups.get(status)
    if (group) group.push(item)
    else groups.set(status, [item])
  }
  const rank = (status: string) => stageOf(status) ?? Infinity
  return [...groups]
    .map(([status, group]) => ({ status, items: group }))
    .sort((a, b) =>
      rank(a.status) === rank(b.status)
        ? a.status.localeCompare(b.status)
        : rank(a.status) - rank(b.status),
    )
}
