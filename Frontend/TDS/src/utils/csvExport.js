import { getIssueTypeText, getRecommendedAction } from '@/data/issueTypes'
import { formatCurrency, formatDate } from '@/utils/utils'
import { createWorkbook } from '@/utils/xlsxWriter'

/** Columns for exporting `issue`-shaped rows (Issues Found, High, Medium). */
export const ISSUE_CSV_COLUMNS = [
  { label: 'Doc No.', value: (r) => r.docNo },
  { label: 'Vendor', value: (r) => r.vendor },
  { label: 'Vendor ID', value: (r) => r.vendorId },
  { label: 'Section', value: (r) => r.section },
  { label: 'Profit Center', value: (r) => r.profitCenter || '' },
  { label: 'User Name', value: (r) => r.userName || '' },
  { label: 'Base Amount', value: (r) => formatCurrency(r.baseAmount) },
  { label: 'TDS Amount', value: (r) => formatCurrency(r.tdsAmount) },
  { label: 'Issue Type', value: (r) => getIssueTypeText(r) },
  { label: 'Severity', value: (r) => r.severity },
  { label: 'Recommended Action', value: (r) => getRecommendedAction(r) },
  { label: 'Date', value: (r) => formatDate(r.date) },
]

/** Columns for exporting validation-row-shaped data (Transactions, Passed, Insufficient Data). */
export const VALIDATION_CSV_COLUMNS = [
  { label: 'Doc No.', value: (r) => r.docNo },
  { label: 'Vendor', value: (r) => r.vendor },
  { label: 'Vendor ID', value: (r) => r.vendorId },
  { label: 'Section', value: (r) => r.section },
  { label: 'Profit Center', value: (r) => r.profitCenter || '' },
  { label: 'User Name', value: (r) => r.userName || '' },
  { label: 'Base Amount', value: (r) => formatCurrency(r.baseAmount) },
  { label: 'TDS Amount', value: (r) => formatCurrency(r.tdsAmount) },
  { label: 'TDS Note', value: (r) => r.tdsNote },
  { label: 'Credit Note / Correction For Doc', value: (r) => (r.rowKind === 'correction' ? r.correctionOf || '' : '') },
  { label: 'Validation Result', value: (r) => r.reason },
  { label: 'Date', value: (r) => formatDate(r.date) },
]

function csvEscape(value) {
  const str = value == null ? '' : String(value)
  return /[",\r\n]/.test(str) ? `"${str.replace(/"/g, '""')}"` : str
}

/**
 * Value written to CSV/Excel. A column may give `excelValue` (a plain number,
 * e.g. an amount) so the spreadsheet can sum and filter it; `value` stays the
 * formatted text shown on screen.
 */
function exportValue(column, row) {
  return column.excelValue ? column.excelValue(row) : column.value(row)
}

/** Header text for flat exports: a grouped column ("TDS Applicable") carries its group. */
function flatLabel(column) {
  return column.group ? `${column.group} - ${column.label}` : column.label
}

/**
 * A CSV built piece by piece, for rows that arrive a page at a time: `add(rows)`
 * as they come, then `download(filename)`.
 */
export function createCsv(columns) {
  // Leading BOM so Excel opens ₹ and other non-ASCII characters correctly.
  const parts = ['\ufeff' + columns.map((c) => csvEscape(flatLabel(c))).join(',')]
  return {
    add(rows) {
      if (!rows.length) return
      parts.push('\r\n' + rows.map((row) => columns.map((c) => csvEscape(exportValue(c, row))).join(',')).join('\r\n'))
    },
    download(filename) {
      saveBlob(filename, new Blob(parts, { type: 'text/csv;charset=utf-8;' }))
    },
  }
}

/**
 * columns: [{ label: 'Doc No.', value: (row) => row.docNo }, ...]
 * Triggers a browser download — no server round-trip, the CSV is built
 * entirely from data already loaded on the page.
 */
export function downloadCsv(filename, columns, rows) {
  const csv = createCsv(columns)
  csv.add(rows)
  csv.download(filename)
}

export function saveBlob(filename, blob) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  // Later: a large file is still being written to disk here.
  setTimeout(() => URL.revokeObjectURL(url), 60_000)
}

/** Same columns/rows shape as downloadCsv — a real .xlsx workbook instead of plain text. */
export function downloadExcel(filename, columns, rows, sheetName = 'Report') {
  const book = createWorkbook()
  book.sheet(sheetName, columns).add(rows)
  saveBlob(filename, book.finish())
}
