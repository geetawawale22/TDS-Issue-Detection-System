import { useEffect, useMemo, useState } from 'react'
import Breadcrumb from '@/components/Common/Breadcrumb'
import DateInput from '@/components/Common/DateInput'
import SearchableSelect from '@/components/Common/SearchableSelect'
import SearchInput from '@/components/Common/SearchInput'
import { useDispatch, useSelector } from 'react-redux'
import { useNavigate } from 'react-router-dom'
import {
  Activity, AlertOctagon, AlertTriangle, CheckCircle2,
  Clock, FileSearch, Database, CalendarDays,
  SlidersHorizontal, RotateCcw, Maximize2, X, BadgeCheck, BadgeX,
} from 'lucide-react'
import IssuesByTypeChart from '@/components/Charts/IssuesByTypeChart'
import SectionComplianceChart from '@/components/Charts/SectionComplianceChart'
import MonthlyTrendChart from '@/components/Charts/MonthlyTrendChart'
import TopVendorsChart from '@/components/Charts/TopVendorsChart'
import issuesService from '@/services/issuesService'
import { financialYearText } from '@/redux/slices/appSlice'
import ledgerService from '@/services/ledgerService'
import {
  resetDashboardFilters, selectDashboardSections, selectDashboardVendorCodeOptions,
  selectDashboardKpis, selectIsLive, selectTrackedScope, selectUsesTrackedIssues, setTrackedDashboard, setTrackedOptions, setDashboardDateFromFilter,
  setDashboardDateToFilter, setDashboardMonthFilter, setDashboardSectionFilter,
  setDashboardVendorCodeFilter,
  setDashboardTdsDeductionFilter, selectDashboardTdsDeductionCounts, setDashboardSearchFilter,
} from '@/redux/slices/issuesSlice'
import '@/components/Common/Common.css'
import './Dashboard.css'

// A click on a chart bar / point opens Open Issues · All Runs (TDS Analysis)
// with that bar's filter plus the Dashboard's own filters.
const OPEN_ISSUES_TAB = 'open-issues'

export default function Dashboard() {
  const [expandedChart, setExpandedChart] = useState(null)
  const navigate = useNavigate()
  const dispatch = useDispatch()
  const { financialYear, lastSyncTime, dataSource, selectedCompanyCode } = useSelector((s) => s.app)
  const firstName = useSelector((s) => s.auth.user?.name?.split(' ')[0]) ?? 'there'
  const kpisLive = useSelector(selectDashboardKpis)
  const uploadIsLive = useSelector(selectIsLive)
  const usesTrackedIssues = useSelector(selectUsesTrackedIssues)
  // Saved issues are real data too, even before a file is uploaded in this browser.
  const [ledgerCounts, setLedgerCounts] = useState(null)
  // Saved transactions are real data too, like saved issues.
  const isLive = uploadIsLive || usesTrackedIssues || Boolean(ledgerCounts)
  const sections = useSelector(selectDashboardSections)
  const vendorCodeOptions = useSelector(selectDashboardVendorCodeOptions)
  const trackingRunId = useSelector((s) => s.issues.uploadMeta?.tracking?.runId ?? null)
  const vendorSelectOptions = useMemo(() => vendorCodeOptions.map(({ vendorCode, supplierName }) => (
    [vendorCode, supplierName ? `${vendorCode} (${supplierName})` : vendorCode]
  )), [vendorCodeOptions])
  const sectionSelectOptions = useMemo(() => sections.map((section) => [section, section]), [sections])

  const tdsDeductionCounts = useSelector(selectDashboardTdsDeductionCounts)
  const {
    dashboardDateFromFilter: dateFromInput,
    dashboardDateToFilter: dateToInput,
    dashboardMonthFilter,
    dashboardVendorCodeFilter,
    dashboardVendorNameFilter,
    dashboardSectionFilter,
    dashboardIssueTypeFilter,
    dashboardTdsDeductionFilter,
    dashboardSearchFilter = '',
  } = useSelector((s) => s.issues)
  // A date range applies only once both dates are picked; one date alone filters nothing yet.
  const dateRangeReady = Boolean(dateFromInput && dateToInput)
  const dateRangePending = Boolean(dateFromInput || dateToInput) && !dateRangeReady
  const dashboardDateFromFilter = dateRangeReady ? dateFromInput : ''
  const dashboardDateToFilter = dateRangeReady ? dateToInput : ''
  const searchText = dashboardSearchFilter.trim()
  // What is typed shows at once; the Dashboard reloads once typing pauses.
  const [searchDraft, setSearchDraft] = useState(dashboardSearchFilter)
  useEffect(() => { setSearchDraft(dashboardSearchFilter) }, [dashboardSearchFilter])
  useEffect(() => {
    if (searchDraft === dashboardSearchFilter) return undefined
    const timer = setTimeout(() => dispatch(setDashboardSearchFilter(searchDraft)), 400)
    return () => clearTimeout(timer)
  }, [dispatch, searchDraft, dashboardSearchFilter])
  // Date range and Month are one filter: only one of them applies at a time.
  const [periodMode, setPeriodMode] = useState(dashboardMonthFilter ? 'month' : 'date')
  const changePeriodMode = (mode) => {
    setPeriodMode(mode)
    // Drop the other mode's values so they don't keep filtering out of sight.
    if (mode === 'month') {
      dispatch(setDashboardDateFromFilter(''))
      dispatch(setDashboardDateToFilter(''))
    } else {
      dispatch(setDashboardMonthFilter(''))
    }
  }
  // Every issue saved across runs: yesterday's and today's add up, each counted once.
  // Added up on the server under the Dashboard filters; reloaded after each analysed file (new run).
  useEffect(() => {
    let cancelled = false
    issuesService.getDashboard({
      company_code: selectedCompanyCode || '',
      financial_year: financialYear || '',
      date_from: dashboardDateFromFilter || undefined,
      date_to: dashboardDateToFilter || undefined,
      month: dashboardMonthFilter || '',
      vendor_code: dashboardVendorCodeFilter !== 'all' ? dashboardVendorCodeFilter : '',
      vendor_name: dashboardVendorNameFilter !== 'all' ? dashboardVendorNameFilter : '',
      section: dashboardSectionFilter !== 'all' ? dashboardSectionFilter : '',
      issue_type: dashboardIssueTypeFilter !== 'all' ? dashboardIssueTypeFilter : '',
      tds: dashboardTdsDeductionFilter !== 'all' ? dashboardTdsDeductionFilter : '',
      search: searchText,
    })
      .then((data) => { if (!cancelled) dispatch(setTrackedDashboard(data)) })
      // Show the latest upload's issues rather than numbers of other filters.
      .catch(() => { if (!cancelled) dispatch(setTrackedDashboard(null)) })
    return () => { cancelled = true }
  }, [
    dispatch, selectedCompanyCode, financialYear, trackingRunId, dashboardDateFromFilter, dashboardDateToFilter,
    dashboardMonthFilter, dashboardVendorCodeFilter, dashboardVendorNameFilter, dashboardSectionFilter,
    dashboardIssueTypeFilter, dashboardTdsDeductionFilter, searchText,
  ])
  const trackedScope = useSelector(selectTrackedScope)
  useEffect(() => {
    let cancelled = false
    issuesService.getDashboardOptions({ companyCode: selectedCompanyCode || '', financialYear: financialYear || '' })
      .then((data) => { if (!cancelled) dispatch(setTrackedOptions({ ...data, scope: trackedScope })) })
      .catch(() => { /* the dropdowns stay as they are */ })
    return () => { cancelled = true }
  }, [dispatch, trackedScope, selectedCompanyCode, financialYear, trackingRunId])
  // Transactions saved across every run (each SAP line once), under the same
  // company / FY / date / vendor / section filters as the issue counts.
  useEffect(() => {
    let cancelled = false
    ledgerService.getTransactionCounts({
      company_code: selectedCompanyCode || '',
      financial_year: financialYear || '',
      date_from: dashboardDateFromFilter || undefined,
      date_to: dashboardDateToFilter || undefined,
      month: dashboardMonthFilter || '',
      vendor_code: dashboardVendorCodeFilter !== 'all' ? dashboardVendorCodeFilter : '',
      vendor_name: dashboardVendorNameFilter !== 'all' ? dashboardVendorNameFilter : '',
      section: dashboardSectionFilter !== 'all' ? dashboardSectionFilter : '',
      search: searchText,
    })
      .then((data) => { if (!cancelled) setLedgerCounts(data) })
      // Keep the latest upload's numbers as the fallback.
      .catch(() => { if (!cancelled) setLedgerCounts(null) })
    return () => { cancelled = true }
  }, [
    selectedCompanyCode, financialYear, trackingRunId, dashboardDateFromFilter, dashboardDateToFilter,
    dashboardMonthFilter, dashboardVendorCodeFilter, dashboardVendorNameFilter, dashboardSectionFilter, searchText,
  ])
  const transactionsValue = ledgerCounts
    ? {
      deducted: ledgerCounts.tdsDeducted,
      not_deducted: ledgerCounts.tdsNotDeducted,
    }[dashboardTdsDeductionFilter] ?? ledgerCounts.transactions
    : kpisLive.transactions
  const deductionCounts = ledgerCounts
    ? { deducted: ledgerCounts.tdsDeducted, notDeducted: ledgerCounts.tdsNotDeducted }
    : tdsDeductionCounts

  const hasDashboardFilters = Boolean(
    dashboardDateFromFilter
    || dashboardDateToFilter
    || dashboardMonthFilter
    || dashboardVendorCodeFilter !== 'all'
    || dashboardVendorNameFilter !== 'all'
    || dashboardSectionFilter !== 'all'
    || dashboardIssueTypeFilter !== 'all'
    || dashboardTdsDeductionFilter !== 'all'
    || Boolean(searchText)
  )
  // Opens the Issues tab on the clicked item, carrying the Dashboard's own
  // filters so the rows there are the ones this Dashboard view counted.
  const navigateToIssues = ({ view = 'issue', ...filters } = {}) => {
    const deducted = dashboardTdsDeductionFilter === 'deducted'
    const deductionView = dashboardTdsDeductionFilter === 'all' ? view : {
      all: deducted ? 'tds_deducted' : 'tds_not_deducted',
      issue: deducted ? 'issue_deducted' : 'issue_not_deducted',
    }[view]
    const params = new URLSearchParams({ view: deductionView })
    Object.entries({
      section: dashboardSectionFilter,
      vendor: dashboardVendorNameFilter,
      // The Issues page has one search box: a chosen vendor code, else the typed search.
      search: dashboardVendorCodeFilter !== 'all' ? dashboardVendorCodeFilter : searchText,
      type: dashboardIssueTypeFilter,
      month: dashboardMonthFilter,
      dateFrom: dashboardDateFromFilter,
      dateTo: dashboardDateToFilter,
      ...filters,
    }).forEach(([key, value]) => {
      if (value && value !== 'all') params.set(key, value)
    })
    navigate(`/issues?${params.toString()}`)
  }

  const chartDefinitions = {
    issuesType: {
      title: 'Issues by Type',
      subtitle: usesTrackedIssues ? 'All runs · open and resolved' : isLive ? 'From latest SAP analysis' : 'Distribution by issue type',
      render: (props = {}) => <IssuesByTypeChart {...props} onBarClick={(row) => navigateToIssues({ tab: OPEN_ISSUES_TAB, type: row.type })} />,
    },
    sectionHealth: {
      title: 'Section-wise Compliance Health',
      subtitle: 'Issue count by TDS section',
      render: (props = {}) => <SectionComplianceChart {...props} onSectionClick={(row) => navigateToIssues({ tab: OPEN_ISSUES_TAB, section: row.section })} />,
    },
    monthlyTrend: {
      title: 'Monthly Trend',
      subtitle: isLive ? 'Issues by posting month, total or by section' : 'Issues found vs. resolved',
      render: (props = {}) => <MonthlyTrendChart {...props} onMonthClick={(row) => navigateToIssues({ tab: OPEN_ISSUES_TAB, month: row.monthKey, ...(row.section ? { section: row.section } : {}) })} />,
    },
    topVendors: {
      title: 'Top Vendors with Issues',
      subtitle: usesTrackedIssues ? 'Highest issue counts across all runs' : isLive ? 'Highest issue counts in this run' : 'Highest open issue counts',
      render: (props = {}) => <TopVendorsChart {...props} onBarClick={(row) => navigateToIssues({ tab: OPEN_ISSUES_TAB, vendor: row.vendor })} />,
    },
  }
  const expandedChartConfig = expandedChart ? chartDefinitions[expandedChart] : null

  function renderChartCard(chartKey) {
    const chart = chartDefinitions[chartKey]
    return (
      <div className="chart-card">
        <div className="chart-card-header">
          <div>
            <p className="chart-title">{chart.title}</p>
            <p className="chart-subtitle">{chart.subtitle}</p>
          </div>
          <button
            className="dashboard-chart-expand-btn"
            type="button"
            title={`Expand ${chart.title}`}
            aria-label={`Expand ${chart.title}`}
            onClick={() => setExpandedChart(chartKey)}
          >
            <Maximize2 size={14} />
          </button>
        </div>
        {chart.render()}
      </div>
    )
  }

  const kpis = [
    {
      label: 'Transactions',
      note: ledgerCounts ? 'All runs' : usesTrackedIssues ? 'Latest analysis' : null,
      value: Number(transactionsValue).toLocaleString('en-IN'),
      icon: Activity,
      tone: 'default',
      target: { view: 'all' },
    },
    {
      // Every saved issue, all runs: Open Issues + Resolved Issues. A total
      // only, not clickable: those two cards open their issues.
      label: 'Issues Found',
      note: usesTrackedIssues ? 'All runs · open + resolved' : null,
      value: Number(kpisLive.issuesFound).toLocaleString('en-IN'),
      icon: FileSearch,
      tone: 'warning',
      target: null,
    },
    {
      label: 'High Severity',
      value: String(kpisLive.high),
      icon: AlertOctagon,
      tone: 'danger',
      target: { severity: 'high' },
    },
    {
      label: 'Medium Severity',
      value: String(kpisLive.medium),
      icon: AlertTriangle,
      tone: 'warning',
      target: { severity: 'medium' },
    },
    {
      label: 'Resolved Issues',
      value: Number(kpisLive.resolved).toLocaleString('en-IN'),
      icon: CheckCircle2,
      tone: 'success',
      // Resolved issues are listed in Correction Center, not TDS Analysis.
      path: '/correction-center',
    },
    {
      label: 'Open Issues',
      value: Number(kpisLive.pending).toLocaleString('en-IN'),
      icon: Clock,
      tone: 'default',
      target: { status: 'open' },
    },
  ]

  const tdsDeductionCards = [
    {
      label: 'TDS Deducted',
      value: deductionCounts.deducted,
      filter: 'deducted',
      icon: BadgeCheck,
      tone: 'success',
      description: ledgerCounts ? 'All runs · rows with TDS amount' : usesTrackedIssues ? 'Latest analysis · rows with TDS amount' : 'Rows with TDS amount',
    },
    {
      label: 'TDS Not Deducted',
      value: deductionCounts.notDeducted,
      filter: 'not_deducted',
      icon: BadgeX,
      tone: 'danger',
      description: ledgerCounts ? 'All runs · rows with no TDS amount' : usesTrackedIssues ? 'Latest analysis · rows with no TDS amount' : 'Rows with no TDS amount',
    },
  ]

  return (
    <div>
      <div className="page-header">
        <div>
          <Breadcrumb current="Dashboard" />
          <h1 className="page-title">Dashboard</h1>
        </div>
      </div>

      <div className="dashboard-banner">
        <div className="dashboard-banner-grid" />
        <div className="dashboard-banner-content">
          <div>
            <p className="dashboard-banner-greeting">Welcome back, {firstName}</p>
            <p className="dashboard-banner-sub">
              {isLive
                ? (ledgerCounts
                  ? 'Issues and transactions from every run, each counted once.'
                  : usesTrackedIssues
                    ? 'Issues from every run (each counted once); transaction counts from your latest SAP analysis.'
                    : 'Showing compliance metrics from your latest SAP analysis.')
                : 'Compliance tracking for your organization'}
            </p>
          </div>
          <div className="dashboard-banner-meta">
            {[
              { icon: CalendarDays, label: 'Financial Year', value: financialYearText(financialYear) },
              { icon: Clock,        label: 'Last Analysed',  value: lastSyncTime },
              { icon: Database,     label: 'Data Source',    value: dataSource.split('—')[0].trim() },
            ].map(({ icon: Icon, label, value }) => (
              <div key={label} className="dashboard-banner-meta-item">
                <Icon size={13} className="dashboard-banner-meta-icon" />
                <div>
                  <div className="dashboard-banner-meta-label">{label}</div>
                  <div className="dashboard-banner-meta-value">{value}</div>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="filter-bar dashboard-filter-bar">
        <div className="filter-bar-top">
          <div className="filter-bar-label">
            <SlidersHorizontal size={14} />Dashboard Filters
          </div>
          {hasDashboardFilters && <span className="dashboard-filter-state">Filtered view</span>}
          {dateRangePending && (
            <span className="dashboard-filter-state dashboard-filter-state--pending">
              Pick both From and To dates to apply the date range
            </span>
          )}
          <SearchInput
            wrapperClassName="dashboard-search"
            value={searchDraft}
            onChange={setSearchDraft}
            onKeyDown={(event) => { if (event.key === 'Enter') dispatch(setDashboardSearchFilter(searchDraft)) }}
            placeholder="Search doc no, vendor code / name, PAN, section, issue type…"
            aria-label="Search the Dashboard"
          />
        </div>
        <div className="filter-bar-controls dashboard-filter-controls">
          <label className="dashboard-filter-control">
            <span>Filter By</span>
            <select
              className="filter-select"
              value={periodMode}
              onChange={(e) => changePeriodMode(e.target.value)}
            >
              <option value="date">Date Range</option>
              <option value="month">Month</option>
            </select>
          </label>
          {periodMode === 'date' ? (
            <>
              <label className="dashboard-filter-control">
                <span>From Date</span>
                <DateInput
                  className="filter-input dashboard-date-filter"
                  value={dateFromInput}
                  onChange={(value) => {
                    dispatch(setDashboardDateFromFilter(value))
                    // A To date before the new From date no longer makes a range.
                    if (value && dateToInput && dateToInput < value) dispatch(setDashboardDateToFilter(''))
                  }}
                />
              </label>
              <label className="dashboard-filter-control">
                <span>To Date</span>
                <DateInput
                  className="filter-input dashboard-date-filter"
                  value={dateToInput}
                  min={dateFromInput || undefined}
                  onChange={(value) => dispatch(setDashboardDateToFilter(value))}
                />
              </label>
            </>
          ) : (
            <label className="dashboard-filter-control dashboard-filter-control-wide">
              <span>Month</span>
              <DateInput
                type="month"
                className="filter-input dashboard-date-filter"
                value={dashboardMonthFilter}
                onChange={(value) => dispatch(setDashboardMonthFilter(value))}
              />
            </label>
          )}
          {/* div, not label: the dropdown holds its own search box and buttons. */}
          <div className="dashboard-filter-control">
            <span>Vendor Code</span>
            <SearchableSelect
              aria-label="Vendor Code"
              allLabel="All Vendor Codes"
              placeholder="Search code or vendor name…"
              options={vendorSelectOptions}
              value={dashboardVendorCodeFilter}
              onChange={(value) => dispatch(setDashboardVendorCodeFilter(value))}
            />
          </div>
          <div className="dashboard-filter-control">
            <span>Section</span>
            <SearchableSelect
              aria-label="Section"
              allLabel="All Sections"
              placeholder="Search section…"
              options={sectionSelectOptions}
              value={dashboardSectionFilter}
              onChange={(value) => dispatch(setDashboardSectionFilter(value))}
            />
          </div>
          <label className="dashboard-filter-control">
            <span>TDS Deduction</span>
            <select
              className="filter-select"
              value={dashboardTdsDeductionFilter}
              onChange={(e) => dispatch(setDashboardTdsDeductionFilter(e.target.value))}
            >
              <option value="all">All Rows</option>
              <option value="deducted">TDS Deducted</option>
              <option value="not_deducted">TDS Not Deducted</option>
            </select>
          </label>
          <button
            className="filter-reset-btn dashboard-filter-reset"
            type="button"
            disabled={!hasDashboardFilters && !dateRangePending}
            onClick={() => dispatch(resetDashboardFilters())}
          >
            <RotateCcw size={12} />Reset
          </button>
        </div>
      </div>

      <div className="kpi-grid">
        {kpis.map((k) => {
          // A card opens another page (path), TDS Analysis with a filter (target),
          // or nothing: Issues Found is a total only.
          const opens = k.path || k.target
          const Card = opens ? 'button' : 'div'
          const cardProps = opens
            ? {
              className: 'kpi-card kpi-card-clickable',
              type: 'button',
              onClick: () => (k.path ? navigate(k.path) : navigateToIssues(k.target)),
              'aria-label': k.path ? `Open ${k.label} in Correction Center` : `Open issues filtered by ${k.label}`,
            }
            : { className: 'kpi-card kpi-card-static' }
          return (
            <Card key={k.label} {...cardProps}>
              <div className="kpi-icon-row">
                <span className="kpi-label">{k.label}</span>
                <div className={`kpi-icon-box ${k.tone}`}>
                  <k.icon size={14} />
                </div>
              </div>
              <span className="kpi-value">{k.value}</span>
              {isLive && (
                <span className="kpi-trend" style={{ color: 'var(--color-text-muted)' }}>
                  {k.note || (usesTrackedIssues ? 'All runs' : 'From SAP run')}
                </span>
              )}
            </Card>
          )
        })}
      </div>

      <div className="dashboard-tds-grid">
        {tdsDeductionCards.map((card) => (
          <button
            key={card.filter}
            className={`kpi-card kpi-card-clickable ${dashboardTdsDeductionFilter === card.filter ? 'is-active' : ''}`}
            type="button"
            onClick={() => dispatch(setDashboardTdsDeductionFilter(
              dashboardTdsDeductionFilter === card.filter ? 'all' : card.filter,
            ))}
            aria-pressed={dashboardTdsDeductionFilter === card.filter}
            aria-label={`Filter dashboard by ${card.label}`}
          >
            <div className="kpi-icon-row">
              <span className="kpi-label">{card.label}</span>
              <div className={`kpi-icon-box ${card.tone}`}>
                <card.icon size={14} />
              </div>
            </div>
            <span className="kpi-value">{Number(card.value).toLocaleString('en-IN')}</span>
            <span className="kpi-trend" style={{ color: 'var(--color-text-muted)' }}>{card.description}</span>
          </button>
        ))}
      </div>

      <div className="chart-grid-2col">
        {renderChartCard('issuesType')}
        {renderChartCard('sectionHealth')}
      </div>

      <div className="chart-grid-2col">
        {renderChartCard('monthlyTrend')}
        {renderChartCard('topVendors')}
      </div>

      {expandedChartConfig && (
        <div className="dashboard-chart-modal-overlay open" onClick={() => setExpandedChart(null)}>
          <div className="dashboard-chart-modal" onClick={(event) => event.stopPropagation()}>
            <div className="dashboard-chart-modal-header">
              <div>
                <p className="chart-title">{expandedChartConfig.title}</p>
                <p className="chart-subtitle">{expandedChartConfig.subtitle}</p>
              </div>
              <button
                className="dashboard-chart-expand-btn"
                type="button"
                title="Collapse chart"
                aria-label="Collapse chart"
                onClick={() => setExpandedChart(null)}
              >
                <X size={15} />
              </button>
            </div>
            <div className="dashboard-chart-modal-body">
              {expandedChartConfig.render({ height: 430, expanded: true })}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
