import { NO_SECTION, hasSection } from '@/utils/sectionAliases'
/**
 * Derive page-level analytics from the active issue list (SAP upload).
 */

// A row is one issue, or one Dashboard cell standing for `cellCount` issues
// (GET /tracked-issues/dashboard adds them up on the server).
function issueWeight(item) {
  return item.cellCount ?? 1
}

function sumWeights(items, matches = () => true) {
  let total = 0
  for (const item of items) if (matches(item)) total += issueWeight(item)
  return total
}

export function countBy(items, keyFn) {
  const map = new Map()
  for (const item of items) {
    const key = keyFn(item)
    if (!key) continue
    map.set(key, (map.get(key) || 0) + issueWeight(item))
  }
  return map
}

/** Chart rows for vendors already counted: [[name, issues]]. */
export function topVendorRows(entries) {
  return entries.map(([name, issuesCount]) => ({
    vendor: String(name),
    name: String(name).split(' ').slice(0, 2).join(' '),
    issues: issuesCount,
  }))
}

export function deriveIssuesBySection(issues) {
  const map = countBy(issues, (i) => i.section)
  return [...map.entries()]
    .map(([section, count]) => ({ section, count }))
    .sort((a, b) => b.count - a.count)
}

export function deriveIssuesByType(issues) {
  const map = countBy(issues, (i) => i.issueTypeLabel || i.category || i.issueType)
  return [...map.entries()]
    .map(([type, count]) => ({ type, count }))
    .sort((a, b) => b.count - a.count)
}

export function deriveTopVendors(issues, limit = 6) {
  const map = countBy(issues, (i) => i.vendor || i.vendorId)
  return topVendorRows([...map.entries()])
    .sort((a, b) => b.issues - a.issues)
    .slice(0, limit)
}

export function deriveDashboardKpis(issues, uploadStats = null) {
  const issuesFound = sumWeights(issues)
  const high = sumWeights(issues, (i) => i.severity === 'high')
  const medium = sumWeights(issues, (i) => i.severity === 'medium')
  const resolved = sumWeights(issues, (i) => i.status === 'resolved')
  const pending = sumWeights(issues, (i) => i.status !== 'resolved' && i.status !== 'rejected')

  const transactions = uploadStats?.transactionsBuilt
    ?? uploadStats?.rowsRead
    ?? null

  return {
    transactions: transactions ?? issuesFound,
    issuesFound,
    high,
    medium,
    resolved,
    pending,
    isLive: Boolean(uploadStats),
  }
}

export function deriveMonthlyTrend(issues) {
  const byMonth = new Map()
  for (const issue of issues) {
    if (!issue.date) continue
    const d = new Date(issue.date)
    if (Number.isNaN(d.getTime())) continue
    const label = d.toLocaleString('en-IN', { month: 'short' })
    const monthKey = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
    if (!byMonth.has(monthKey)) byMonth.set(monthKey, { month: label, monthKey, issues: 0, resolved: 0 })
    const row = byMonth.get(monthKey)
    row.issues += issueWeight(issue)
    if (issue.status === 'resolved') row.resolved += issueWeight(issue)
  }
  // Year-month keys sort chronologically, so an FY upload runs Apr → Mar.
  const rows = [...byMonth.values()].sort((a, b) => a.monthKey.localeCompare(b.monthKey))
  if (rows.length === 0) {
    return [{ month: 'Current', monthKey: null, issues: sumWeights(issues), resolved: sumWeights(issues, (i) => i.status === 'resolved') }]
  }
  return rows.map(({ month, monthKey, issues: iss, resolved }) => ({ month, monthKey, issues: iss, resolved }))
}

export const SECTION_TREND_OTHERS = 'Others'

/**
 * Issue counts per posting month split by TDS section, for the stacked
 * "By Section" and "Compare" views of the Monthly Trend chart. The top
 * `limit` sections keep their own series; the rest are grouped as Others.
 * Months are chronological (Apr → Mar for an FY upload).
 */
export function deriveSectionMonthlyTrend(issues, limit = 5) {
  const sectionOf = (issue) => (hasSection(issue.section) ? String(issue.section).trim().toUpperCase() : NO_SECTION)
  const totals = countBy(issues.filter((i) => i.date), sectionOf)
  const ranked = [...totals.entries()].sort((a, b) => b[1] - a[1]).map(([section]) => section)
  const sections = ranked.slice(0, limit)
  const kept = new Set(sections)
  if (ranked.length > limit) sections.push(SECTION_TREND_OTHERS)

  const byMonth = new Map()
  for (const issue of issues) {
    if (!issue.date) continue
    const d = new Date(issue.date)
    if (Number.isNaN(d.getTime())) continue
    const monthKey = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
    if (!byMonth.has(monthKey)) {
      const row = { month: d.toLocaleString('en-IN', { month: 'short' }), monthKey, total: 0 }
      sections.forEach((section) => { row[section] = 0 })
      byMonth.set(monthKey, row)
    }
    const row = byMonth.get(monthKey)
    const section = sectionOf(issue)
    row[kept.has(section) ? section : SECTION_TREND_OTHERS] += issueWeight(issue)
    row.total += issueWeight(issue)
  }
  const months = [...byMonth.values()].sort((a, b) => a.monthKey.localeCompare(b.monthKey))
  return { sections, months }
}
