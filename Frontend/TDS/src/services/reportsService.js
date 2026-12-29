import api from './api'
import { selectedValues } from '@/utils/multiFilter'

// Repeated keys (company=a&company=b), as FastAPI expects.
const listParams = { paramsSerializer: { indexes: null } }
// Reports stream many pages: they show their own progress and are not kept in the page cache.
const quiet = { ...listParams, skipGlobalLoader: true, cache: false }

const EXPORT_PAGE_SIZE = 5000

/** Reports page filters (and optionally a date period) -> /reports query parameters. */
export function reportParams({ financialYear, filters, period } = {}) {
  const hasPeriod = period && period.mode !== 'all' && (period.from || period.to)
  return {
    financial_year: financialYear || '',
    company: selectedValues(filters.companyCodes) || [],
    date_from: filters.dateFrom || undefined,
    date_to: filters.dateTo || undefined,
    month: filters.month || '',
    vendor_code: filters.vendorCode === 'all' ? '' : filters.vendorCode,
    section: filters.section === 'all' ? '' : filters.section,
    // The page's search box (the viewers send their own search as `search`).
    data_search: String(filters.search || '').trim(),
    basis: period?.basis || 'postingDate',
    period_from: (hasPeriod && period.from) || undefined,
    period_to: (hasPeriod && period.to) || undefined,
  }
}

/** Reports built on the server from saved data (every run), not one uploaded file. `kind`: 'category' | 'issue-status'. */
const reportsService = {
  /** Company, vendor and section dropdowns. */
  async getOptions(params) {
    const { data } = await api.get('/reports/options', { params, ...listParams, skipGlobalLoader: true })
    return data
  },

  /** Counts and totals (per category, or by status and age). */
  async getSummary(kind, params) {
    const { data } = await api.get(`/reports/${kind}/summary`, { params, ...listParams })
    return data
  },

  /** One page of rows. `view`: tab, search, status / age, sort, descending, page, page_size, totals. */
  async getRows(kind, params, view) {
    const { data } = await api.get(`/reports/${kind}/rows`, { params: { ...params, ...view }, ...listParams, skipGlobalLoader: true })
    return data
  },

  /** [{ month, count }] with rows, newest first, for the export dialog. */
  async getMonths(kind, params, view = {}) {
    const { data } = await api.get(`/reports/${kind}/months`, { params: { ...params, ...view }, ...quiet })
    return data.months || []
  },

  /** How many rows a view holds. */
  async count(kind, params, view = {}) {
    const { data } = await api.get(`/reports/${kind}/rows`, { params: { ...params, ...view, page: 1, page_size: 1 }, ...quiet })
    return data.total || 0
  },

  /** Every row of a view, page by page: `onPage(rows)` for each. `tabs` are read one after the other. */
  async eachPage(kind, params, view, tabs, onPage) {
    for (const tab of tabs) {
      const load = (page) => {
        const request = api.get(`/reports/${kind}/rows`, {
          params: { ...params, ...view, tab, page, page_size: EXPORT_PAGE_SIZE, totals: false }, ...quiet,
        })
        request.catch(() => {}) // reported where it is awaited; not if the export stopped before
        return request
      }
      let next = load(1)
      for (let page = 1; next; page += 1) {
        const { items } = (await next).data
        // The next page loads while this one is written.
        next = items.length < EXPORT_PAGE_SIZE ? null : load(page + 1)
        if (items.length) onPage(items)
      }
    }
  },
}

export default reportsService
