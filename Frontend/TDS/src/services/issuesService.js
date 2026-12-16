import api from './api'

const issuesService = {
  async getTrackedIssues({ status = 'open', search = '', resolutionType = '', run = '', seenInRun = null, tds = '', severity = '', partial = false, issueTab = '', page = 1, pageSize = 50, companyCode = '', financialYear = '', barFilters = {} } = {}) {
    const { data } = await api.get('/tracked-issues', {
      params: { ...barFilters, status, search, resolution_type: resolutionType, run, ...(seenInRun != null ? { seen_in_run: seenInRun } : {}), tds, severity, partial, issue_tab: issueTab, page, page_size: pageSize, company_code: companyCode || '', financial_year: financialYear || '' },
      paramsSerializer: { indexes: null },
    })
    return data
  },

  /** Dashboard cards and charts over every saved issue, added up on the server under the Dashboard filters. */
  async getDashboard(params) {
    const { data } = await api.get('/tracked-issues/dashboard', { params })
    return data
  },

  /** Dashboard dropdowns (vendors, sections) and the open issue count, for the selected company / FY. */
  async getDashboardOptions({ companyCode = '', financialYear = '' } = {}) {
    const { data } = await api.get('/tracked-issues/dashboard-options', {
      params: { company_code: companyCode, financial_year: financialYear },
      skipGlobalLoader: true,
    })
    return data
  },

  /**
   * Issue book across every run (each issue once) plus the latest run's counts, for the selected company / FY.
   * With seenInRun: also openSeenInRun, the open issues that run raised ("Issues · Latest Analysis").
   */
  async getTrackedIssueSummary({ companyCode = '', financialYear = '', barFilters = {}, seenInRun = null } = {}) {
    const { data } = await api.get('/tracked-issues/summary', {
      params: {
        ...barFilters,
        company_code: companyCode || '',
        financial_year: financialYear || '',
        ...(seenInRun != null ? { seen_in_run: seenInRun } : {}),
      },
      paramsSerializer: { indexes: null },
    })
    return data
  },

  async getRuleRuns(limit = 20) {
    const { data } = await api.get('/tracked-issues/runs', { params: { limit } })
    return data
  },

  /**
   * Newest analysis of the user's companies, shaped like an analysis result
   * (serverOnly: its rows stay on the server), or null. Loaded when this
   * browser has no copy of it (after a sign-in, another machine, a scheduled pull).
   */
  async getLatestAnalysis() {
    const { data } = await api.get('/tracked-issues/latest-analysis', { skipGlobalLoader: true, cache: false })
    return data.analysis || null
  },

  /** When the newest analysis ran for the company on screen ({ createdAt: null } if never). */
  async getLastRun(companyCode = '') {
    const { data } = await api.get('/tracked-issues/last-run', { params: { company_code: companyCode || '' }, skipGlobalLoader: true })
    return data
  },

  /** Saved SAP lines of every run for Match SAP Rows on Open Issues (doc no. / vendor / PAN / section search). */
  async getMatchRows({ q = '', companyCode = '', excludeDoc = '' } = {}) {
    const { data } = await api.get('/tracked-issues/match-rows', {
      params: { q, company_code: companyCode || '', exclude_doc: excludeDoc || '' },
      skipGlobalLoader: true,
    })
    return data
  },

  /** Line details for one saved issue's Review drawer (LDC certificate, WTax type/code, sections). */
  async getTrackedIssueDetails(issueId) {
    const { data } = await api.get(`/tracked-issues/${issueId}/details`, { skipGlobalLoader: true })
    return data || {}
  },

  /** Whether a rule run is still saved (false once clear_analysis.py wiped it). */
  async ruleRunExists(runId) {
    const { data } = await api.get(`/tracked-issues/runs/${runId}/exists`, { skipGlobalLoader: true })
    return Boolean(data?.exists)
  },
}

export default issuesService
